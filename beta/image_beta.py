"""Run local Diffusers image generation in a separate GPU process."""
import json
import os
import sys
import base64
import asyncio
import re
import subprocess
import inspect
import time
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from io import BytesIO
from pathlib import Path

MODEL_ID = 'black-forest-labs/FLUX.2-klein-4B'
MODEL_9B = 'black-forest-labs/FLUX.2-klein-9B'
QWEN_IMAGE_BASE = 'Qwen/Qwen-Image-2.1'
ENCODER_REPO = 'ponpoke/flux2-klein-4b-uncensored-text-encoder'
ENCODER_FOLDER = 'flux2-klein-4b-uncensored-text-encoder'
ENCODER_GGUF = 'flux2-klein-4b-uncensored-q4_k_m.gguf'
MODEL_FILES = ['model_index.json', 'scheduler/*', 'tokenizer/*', 'text_encoder/*', 'transformer/*', 'vae/*']
ASPECT_RATIO_PATTERN = r'^(?:auto|[1-9][0-9]{0,3}:[1-9][0-9]{0,3})$'
RESOLUTIONS = (512, 768, 1024, 1280, 2048)


def is_local_diffusion_gguf(value):
    path=Path(value)
    return path.is_absolute() and path.suffix.lower()=='.gguf'


def image_model_source(value):
    value=value.strip().strip('"')
    path = Path(value)
    if path.is_absolute():
        if is_local_diffusion_gguf(value):
            from .models import ModelCatalog
            from helpers.model_context import metadata

            path=ModelCatalog.validate_asset(path)
            if metadata(path).get('general.architecture')!='qwen_image21':
                raise ValueError('Choose a Qwen Image 2.1 diffusion GGUF or a complete Diffusers model folder.')
            return str(path)
        if not (path / 'model_index.json').is_file():
            raise ValueError('Choose a Diffusers folder containing model_index.json.')
        return str(path)
    if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*', value) and '..' not in value:
        return value
    raise ValueError('Enter a Hugging Face model ID or select a local Diffusers folder or Qwen Image 2.1 GGUF.')


def image_dimensions(resolution, aspect_ratio, reference_size=None):
    if resolution not in RESOLUTIONS:
        raise ValueError('Choose a supported image resolution.')
    if not re.fullmatch(ASPECT_RATIO_PATTERN, aspect_ratio):
        raise ValueError('Use a positive aspect ratio such as 16:9.')
    width, height = (reference_size or (1, 1)) if aspect_ratio == 'auto' else map(int, aspect_ratio.split(':'))
    scale = resolution / max(width, height)
    return tuple(max(128, round(side * scale / 32) * 32) for side in (width, height))


def load_edit_mask(value):
    from PIL import Image
    if not value.startswith('data:image/png;base64,') or len(value) > 2_000_000:
        raise ValueError('Choose a valid painted image selection.')
    try:
        payload = base64.b64decode(value.split(',', 1)[1], validate=True)
        with Image.open(BytesIO(payload)) as image:
            if image.format != 'PNG' or max(image.size) > 1024:
                raise ValueError('The painted selection is too large.')
            mask = image.convert('RGBA').getchannel('A').point(lambda alpha: 255 if alpha >= 128 else 0)
        if not mask.getbbox():
            raise ValueError('Paint the area you want to edit first.')
        return mask
    except (OSError, TypeError, base64.binascii.Error, Image.DecompressionBombError) as exc:
        raise ValueError('Choose a valid painted image selection.') from exc


def painted_crop(mask):
    left, top, right, bottom = mask.getbbox()
    width, height = mask.size
    padding = max(8, round(min(width, height) * .06), round(max(right-left, bottom-top) * .28))
    return (max(0, left-padding), max(0, top-padding), min(width, right+padding), min(height, bottom+padding))


def blended_mask(mask, amount):
    from PIL import ImageChops, ImageFilter

    left, top, right, bottom = mask.getbbox()
    if not amount:
        return mask
    short_side = min(right-left, bottom-top)
    radius = min(32, short_side * .1, max(1, short_side * .045)) * amount / 55
    transition = mask.filter(ImageFilter.GaussianBlur(radius)).point(lambda alpha: min(255, alpha * 1.12))
    return ImageChops.darker(mask, transition)


def qwen_companions(publish, allow_download=False):
    from filelock import FileLock
    from huggingface_hub import HfApi, hf_hub_url, snapshot_download
    from helpers.checkpoint_download import download_resumable

    from huggingface_hub.errors import LocalEntryNotFoundError

    missing='The Qwen GGUF is installed, but its text encoder and VAE are missing. Automatic downloads are off.'
    try:
        components=Path(snapshot_download(QWEN_IMAGE_BASE,local_files_only=not allow_download,allow_patterns=[
            'model_index.json','transformer/config.json','scheduler/*','vae/*.json','text_encoder/*.json','tokenizer/*','processor/*']))
    except LocalEntryNotFoundError as exc:
        raise RuntimeError(missing) from exc
    index_path=components/'text_encoder/model.safetensors.index.json'
    if not index_path.is_file():raise RuntimeError(missing)
    index=json.loads(index_path.read_text(encoding='utf-8'))
    names={f'text_encoder/{name}' for name in index['weight_map'].values()}
    names.add('vae/diffusion_pytorch_model.safetensors')
    if all((components/name).is_file() for name in names):return str(components)
    if not allow_download:raise RuntimeError(missing)
    with FileLock(str(components/'.v6-download.lock')):
        if all((components/name).is_file() for name in names):return str(components)
        files=HfApi().model_info(QWEN_IMAGE_BASE,revision=components.name,files_metadata=True).siblings
        weights=[file for file in files if file.rfilename in names]
        if len(weights)!=len(names) or any(not file.size or not file.lfs for file in weights):
            raise RuntimeError('Could not verify the Qwen supporting weights on Hugging Face.')
        total=sum(file.size for file in weights)
        transferred={file.rfilename:file.size for file in weights if (components/file.rfilename).is_file()}
        lock=threading.Lock()

        def report(name,count):
            with lock:
                transferred[name]=count
                publish({'phase':'loading','step':0,'downloaded_bytes':sum(transferred.values()),'download_total':total})

        def fetch(file):
            name=file.rfilename
            url=hf_hub_url(QWEN_IMAGE_BASE,name,revision=components.name)
            download_resumable(url,components/name,file.size,file.lfs.sha256,lambda count:report(name,count))

        publish({'phase':'loading','step':0,'downloaded_bytes':sum(transferred.values()),'download_total':total})
        with ThreadPoolExecutor(max_workers=2) as executor:
            list(executor.map(fetch,weights))
        publish({'phase':'loading','step':0})
    return str(components)


def load_qwen3_gguf_encoder(file, config, dtype):
    import torch
    from accelerate import init_empty_weights
    from gguf import GGUFReader
    from gguf.quants import dequantize
    from transformers import Qwen3ForCausalLM
    from transformers.modeling_gguf_pytorch_utils import get_gguf_hf_weights_map

    with init_empty_weights():
        encoder = Qwen3ForCausalLM(config)
    mapping = get_gguf_hf_weights_map(encoder)
    weights = {}
    # Keep only the final dtype between tensors, instead of collecting a full FP32 state dict.
    for tensor in GGUFReader(str(file)).tensors:
        name = mapping.get(tensor.name)
        if name is not None:
            array = dequantize(tensor.data,tensor.tensor_type)
            if not array.flags.writeable:
                array = array.copy()
            weights[name] = torch.from_numpy(array).to(dtype)
    missing, unexpected = encoder.load_state_dict(weights,strict=False,assign=True)
    allowed_missing = {'lm_head.weight'} if config.tie_word_embeddings else set()
    if set(missing)-allowed_missing or unexpected:
        raise ValueError('The GGUF encoder is missing required Klein 4B weights or contains incompatible tensors.')
    encoder.tie_weights()
    return encoder.eval()


class ImageWorker:
    def __init__(self, cwd):
        self.cwd = cwd
        self.process = None
        self.interpreter = None
        self.idle_timer = None

    async def close(self):
        if self.idle_timer is not None:
            self.idle_timer.cancel();self.idle_timer=None
        process, self.process = self.process, None
        if process is None:
            return
        if process.returncode is None:
            import psutil
            try:children=psutil.Process(process.pid).children(recursive=True)
            except psutil.Error:children=[]
            for child in reversed(children):
                try:child.kill()
                except psutil.Error:pass
            try:
                process.kill()
            except ProcessLookupError:
                pass
        await process.wait()

    async def render(self, request):
        try:
            if self.idle_timer is not None:
                self.idle_timer.cancel();self.idle_timer=None
            interpreter = sys.executable
            qwen_gguf=is_local_diffusion_gguf(request['model'])
            if qwen_gguf:
                runtime=Path(self.cwd)/'runtime/qwen-image21/Scripts/python.exe'
                if not runtime.is_file():raise RuntimeError('The Qwen Image 2.1 runtime is missing.')
                interpreter=str(runtime)
            if self.process is not None and self.interpreter!=interpreter:
                await self.close()
            if self.process is None or self.process.returncode is not None:
                log=Path(self.cwd)/'logs/beta/image-worker.log'
                log.parent.mkdir(parents=True,exist_ok=True)
                with log.open('ab') as stderr:
                    self.process = await asyncio.create_subprocess_exec(
                        interpreter, '-m', 'beta.image_beta', cwd=self.cwd,
                        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,stderr=stderr,
                        env=dict(os.environ,V6_IMAGE_PARENT_PID=str(os.getpid())),
                        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                self.interpreter=interpreter
            self.process.stdin.write(json.dumps(request).encode('ascii') + b'\n')
            await self.process.stdin.drain()
            line = await asyncio.wait_for(self.process.stdout.readline(), timeout=28800 if qwen_gguf else 1200)
            if not line:
                raise RuntimeError('The image worker exited before returning an image. See logs/beta/image-worker.log.')
            result = json.loads(line)
            if not result['ok']:
                raise RuntimeError(result['error'])
            self.idle_timer=asyncio.get_running_loop().call_later(90,self.schedule_idle_close)
            return result.get('timing')
        except (Exception, asyncio.CancelledError):
            await self.close()
            raise

    def schedule_idle_close(self):
        async def close_if_idle():
            if self.idle_timer is not None:await self.close()
        asyncio.create_task(close_if_idle())


def render(prompt, output, reference=None, preview=None, resolution=1024, aspect_ratio='auto', region=None, mask=None,
           steps=4, model=MODEL_ID, encoder='stock', encoder_path='', seed=None, guidance=None, strength=None, models=None,
           edge_blend=55, allow_qwen_download=False):
    def publish(data):
        if preview:
            path = Path(preview)
            temporary = path.with_suffix('.tmp')
            temporary.write_text(json.dumps(data),encoding='utf-8')
            temporary.replace(path)

    os.environ.setdefault('HF_HUB_DISABLE_XET', '1')
    import torch
    from PIL import Image, ImageOps

    if not torch.cuda.is_available():
        raise RuntimeError('Create image requires CUDA-enabled PyTorch.')
    reference_image = None
    if reference:
        with Image.open(reference) as image:
            reference_image = ImageOps.exif_transpose(image).convert('RGB')
    original_image = None
    region_box = None
    edit_mask = load_edit_mask(mask) if mask is not None else None
    if edit_mask is not None:
        if reference_image is None:
            raise ValueError('Painted area editing requires a reference image.')
        edit_mask = edit_mask.resize(reference_image.size, Image.Resampling.NEAREST)
        selected = edit_mask.getbbox()
        if selected is None:
            raise ValueError('Select a larger image area.')
        left, top, right, bottom = selected
        region = (left / reference_image.width, top / reference_image.height,
                  (right - left) / reference_image.width, (bottom - top) / reference_image.height)
    if region is not None:
        if reference_image is None:
            raise ValueError('Area editing requires a reference image.')
        x, y, width, height = region
        if not all(0 <= value <= 1 for value in region) or width <= 0 or height <= 0 or x + width > 1.000001 or y + height > 1.000001:
            raise ValueError('Choose a valid image area.')
        with Image.open(reference) as source:
            source = ImageOps.exif_transpose(source)
            original_image = source.convert('RGBA' if 'A' in source.getbands() or 'transparency' in source.info else 'RGB')
        region_box = (int(x * original_image.width), int(y * original_image.height),
                      min(original_image.width, round((x + width) * original_image.width)),
                      min(original_image.height, round((y + height) * original_image.height)))
        if edit_mask is not None:
            region_box = painted_crop(edit_mask)
        if region_box[2] <= region_box[0] or region_box[3] <= region_box[1]:
            raise ValueError('Select a larger image area.')
        reference_image = original_image.crop(region_box).convert('RGB')
        aspect_ratio = 'auto'
    reference_size = reference_image.size if reference_image else None
    output_size = image_dimensions(resolution, aspect_ratio, reference_size)
    builtin = model in (MODEL_ID, MODEL_9B)
    qwen_gguf = is_local_diffusion_gguf(model)
    key = (model, encoder, encoder_path, bool(reference_image) and not (builtin or qwen_gguf))
    if models is None:
        models = {}
    if key not in models:
        publish({'phase':'loading','step':0})
        models.clear()
        if builtin:
            from diffusers import Flux2KleinPipeline
            from huggingface_hub import snapshot_download
            from huggingface_hub.errors import GatedRepoError
            try:
                weights = snapshot_download(model, allow_patterns=MODEL_FILES, token=False if model == MODEL_ID else None)
                components = {}
                if model == MODEL_ID and encoder == 'ponpoke':
                    from transformers import Qwen3Config, Qwen3ForCausalLM
                    folder = Path(snapshot_download(ENCODER_REPO, allow_patterns=[
                        ENCODER_FOLDER + '/config.json', ENCODER_FOLDER + '/model.safetensors'])) / ENCODER_FOLDER
                    original = Qwen3Config.from_pretrained(Path(weights) / 'text_encoder', local_files_only=True)
                    replacement = Qwen3Config.from_pretrained(folder, local_files_only=True)
                    fields = ('hidden_size', 'num_hidden_layers', 'vocab_size', 'num_attention_heads', 'num_key_value_heads')
                    if any(getattr(original, field)!=getattr(replacement, field) for field in fields):
                        raise ValueError('The replacement encoder does not match the Klein 4B text encoder.')
                    components['text_encoder'] = Qwen3ForCausalLM.from_pretrained(
                        folder, torch_dtype=torch.bfloat16, local_files_only=True, use_safetensors=True)
                elif model == MODEL_ID and encoder == 'ponpoke-gguf':
                    from transformers import Qwen3Config
                    from huggingface_hub import hf_hub_download
                    from helpers.model_context import metadata
                    file = Path(encoder_path or hf_hub_download(ENCODER_REPO, ENCODER_GGUF))
                    config = Qwen3Config.from_pretrained(Path(weights) / 'text_encoder', local_files_only=True)
                    data = metadata(file)
                    if (data.get('general.architecture'), data.get('qwen3.embedding_length'),
                            data.get('qwen3.block_count')) != ('qwen3', config.hidden_size, config.num_hidden_layers):
                        raise ValueError('Choose a compatible Qwen3 GGUF encoder for FLUX.2 Klein 4B.')
                    components['text_encoder'] = load_qwen3_gguf_encoder(file,config,torch.bfloat16)
            except GatedRepoError as exc:
                raise RuntimeError('Accept the model terms on Hugging Face and sign in locally with hf auth login.') from exc
            pipeline = Flux2KleinPipeline.from_pretrained(weights, torch_dtype=torch.bfloat16, local_files_only=True, **components)
        elif qwen_gguf:
            try:
                from diffusers import GGUFQuantizationConfig, QwenImage21Pipeline, QwenImage21Transformer2DModel
            except ImportError as exc:
                raise RuntimeError('The image runtime does not support Qwen Image 2.1. Check its Diffusers and Transformers installation.') from exc
            components=qwen_companions(publish,allow_qwen_download)
            transformer=QwenImage21Transformer2DModel.from_single_file(
                str(model),config=components,subfolder='transformer',
                quantization_config=GGUFQuantizationConfig(compute_dtype=torch.bfloat16),torch_dtype=torch.bfloat16)
            pipeline=QwenImage21Pipeline.from_pretrained(components,transformer=transformer,torch_dtype=torch.bfloat16,local_files_only=True)
        else:
            from diffusers import AutoPipelineForImage2Image, AutoPipelineForText2Image
            loader = AutoPipelineForImage2Image if reference_image else AutoPipelineForText2Image
            source = image_model_source(model)
            pipeline = loader.from_pretrained(source, torch_dtype=torch.float16, token=False,
                                              trust_remote_code=False, use_safetensors=True)
        if qwen_gguf or model == MODEL_9B:
            pipeline.enable_sequential_cpu_offload()
            if model == MODEL_9B and hasattr(pipeline.vae, 'enable_tiling'):
                pipeline.vae.enable_tiling()
        else:
            pipeline.enable_model_cpu_offload()
        models[key] = pipeline
    pipeline = models[key]
    parameters = inspect.signature(pipeline.__call__).parameters if not builtin else {}
    kwargs = dict(zip(('width', 'height'), output_size)) if builtin else {
        name: size for name, size in zip(('width', 'height'), output_size) if name in parameters}
    if reference_image:
        if qwen_gguf:
            reference_image.thumbnail(output_size, Image.Resampling.LANCZOS)
        elif builtin:
            reference_image.thumbnail(output_size, Image.Resampling.LANCZOS)
        else:
            reference_image = ImageOps.fit(reference_image, output_size, Image.Resampling.LANCZOS)
            if 'strength' in parameters:
                kwargs['strength'] = max(.65, 1 / steps) if strength is None else max(strength, 1 / steps)
            elif strength is not None:
                raise ValueError('This editing pipeline does not support edit strength.')
        kwargs['image'] = [reference_image] if qwen_gguf else reference_image

    @torch.inference_mode()
    def show_step(pipe, index, timestep, state):
        progress = {'phase':'rendering','step':index+1,'steps':steps}
        publish(progress)
        if index == steps - 1:
            publish({**progress,'phase':'saving'})
            return state
        if model != MODEL_ID:
            return state
        try:
            grid_height = kwargs['height'] // (pipe.vae_scale_factor * 2)
            grid_width = kwargs['width'] // (pipe.vae_scale_factor * 2)
            packed = state['latents'].detach()
            grid = packed.transpose(1, 2).reshape(packed.shape[0], packed.shape[2], grid_height, grid_width)
            # Decode a reduced latent grid to keep previews inexpensive.
            grid = torch.nn.functional.avg_pool2d(grid, kernel_size=2)
            mean = pipe.vae.bn.running_mean.to(grid).view(1, -1, 1, 1)
            variance = pipe.vae.bn.running_var.to(grid).view(1, -1, 1, 1)
            latents = pipe._unpatchify_latents(grid * (variance + pipe.vae.config.batch_norm_eps).sqrt() + mean)
            decoded = pipe.vae.decode(latents, return_dict=False)[0]
            frame = pipe.image_processor.postprocess(decoded, output_type='pil')[0]
            buffer = BytesIO()
            frame.convert('RGB').save(buffer, format='JPEG', quality=75)
            publish({**progress,
                     'image':'data:image/jpeg;base64,'+base64.b64encode(buffer.getvalue()).decode('ascii')})
        except Exception as exc:
            print(f'Image preview unavailable: {type(exc).__name__}', file=sys.stderr)
        return state

    if qwen_gguf:
        kwargs.update(negative_prompt=' ',true_cfg_scale=5.0 if guidance is None else guidance,use_kv_cache=True)
    elif builtin:
        kwargs['guidance_scale'] = 1.0
    elif guidance is not None:
        if 'guidance_scale' not in parameters:
            raise ValueError('This image pipeline does not support guidance scale.')
        kwargs['guidance_scale'] = guidance
    if seed is not None:
        if not builtin and 'generator' not in parameters:
            raise ValueError('This image pipeline does not support a fixed seed.')
        kwargs['generator'] = torch.Generator(device='cpu').manual_seed(seed)
    if preview and (builtin or 'callback_on_step_end' in parameters):
        kwargs['callback_on_step_end'] = show_step
    publish({'phase':'preparing' if builtin and model == MODEL_ID else 'rendering','step':0})
    started = time.perf_counter()
    image = pipeline(prompt=prompt, num_inference_steps=steps, **kwargs).images[0]
    elapsed = time.perf_counter() - started
    rendered_pixels = image.width * image.height
    if image.size != output_size:
        image = ImageOps.fit(image, output_size, Image.Resampling.LANCZOS)
    if original_image is not None:
        patch_size = (region_box[2] - region_box[0], region_box[3] - region_box[1])
        patch_mask = blended_mask(edit_mask.crop(region_box), edge_blend) if edit_mask is not None else None
        patch_image = image.resize(patch_size, Image.Resampling.LANCZOS).convert(original_image.mode)
        if patch_mask is not None and original_image.mode == 'RGBA':
            patch_image.putalpha(original_image.getchannel('A').crop(region_box))
        original_image.paste(patch_image, region_box[:2], patch_mask)
        image = original_image
    publish({'phase':'saving','step':steps,'steps':steps})
    image.save(Path(output), format='PNG')
    publish({'phase':'complete','step':steps,'steps':steps})
    # The pipeline offloads its weights at the end of inference. Release the allocator's unused GPU blocks.
    torch.cuda.empty_cache()
    return {'seconds': elapsed, 'pixels': rendered_pixels, 'steps': steps,
            'gpu': torch.cuda.get_device_name()}


if __name__ == '__main__':
    parent=os.environ.get('V6_IMAGE_PARENT_PID')
    if parent:
        import psutil

        def wait_for_parent():
            try:psutil.Process(int(parent)).wait()
            except psutil.NoSuchProcess:pass
            os._exit(0)

        threading.Thread(target=wait_for_parent,daemon=True).start()
    models = {}
    for line in sys.stdin.buffer:
        try:
            with redirect_stdout(sys.stderr):
                timing = render(**json.loads(line), models=models)
            result = {'ok': True, 'timing': timing}
        except Exception as exc:
            from traceback import print_exc
            print_exc(file=sys.stderr)
            result = {'ok': False, 'error': str(exc)[:400]}
        print(json.dumps(result), flush=True)
