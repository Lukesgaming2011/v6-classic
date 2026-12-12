"""Exercise Gemma4Unified + Windows CUDA + NF4 + LoRA on a TINY random model.

This is an optimizer/integration smoke check, NOT training or evaluating V6's 12B.
"""
import json
from pathlib import Path
import tempfile
import torch
from transformers import Gemma4UnifiedConfig,Gemma4UnifiedForConditionalGeneration,BitsAndBytesConfig
from peft import LoraConfig,get_peft_model,prepare_model_for_kbit_training


def main():
    torch.manual_seed(42)
    config=Gemma4UnifiedConfig(text_config=dict(vocab_size=64,hidden_size=32,intermediate_size=64,
        num_hidden_layers=2,num_attention_heads=2,num_key_value_heads=1,num_global_key_value_heads=1,
        head_dim=16,global_head_dim=16,max_position_embeddings=128,sliding_window=32,
        layer_types=['sliding_attention','full_attention'],attention_k_eq_v=True),
        vision_config=None,audio_config=None,image_token_id=60,audio_token_id=61,video_token_id=62,
        boi_token_id=57,eoi_token_id=58,boa_token_id=55,eoa_token_index=56)
    dtype=torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
    with tempfile.TemporaryDirectory(prefix='v6-qlora-smoke-') as folder:
        Gemma4UnifiedForConditionalGeneration(config).save_pretrained(folder)
        base=Gemma4UnifiedForConditionalGeneration.from_pretrained(folder,device_map={'':0},dtype=dtype,
             attn_implementation='sdpa',quantization_config=BitsAndBytesConfig(load_in_4bit=True,
             bnb_4bit_quant_type='nf4',bnb_4bit_use_double_quant=True,bnb_4bit_compute_dtype=dtype))
        base=prepare_model_for_kbit_training(base,use_gradient_checkpointing=True,
                       gradient_checkpointing_kwargs={'use_reentrant':False})
        targets=[n for n,_ in base.named_modules() if '.layers.' in n and n.endswith(('.q_proj','.v_proj'))]
        model=get_peft_model(base,LoraConfig(r=2,lora_alpha=4,lora_dropout=0,target_modules=targets,bias='none'))
        model.config.use_cache=False;model.train()
        parameters=[p for p in model.parameters() if p.requires_grad]
        before=[p.detach().clone() for p in parameters]
        optimizer=torch.optim.AdamW(parameters,lr=1e-3)
        tokens=torch.tensor([[2,5,6,7,8,9,10,1]],device='cuda')
        labels=tokens.clone();labels[:,:4]=-100
        losses=[]
        for step in range(3):
            optimizer.zero_grad(set_to_none=True)
            with torch.autocast('cuda',dtype=dtype): loss=model(input_ids=tokens,labels=labels).loss
            if not torch.isfinite(loss): raise RuntimeError('Nonfinite smoke loss')
            loss.backward();torch.nn.utils.clip_grad_norm_(parameters,1,error_if_nonfinite=True);optimizer.step()
            losses.append(float(loss.detach().cpu()))
        changed=sum(not torch.equal(old,new) for old,new in zip(before,parameters))
        if not changed: raise RuntimeError('No adapter update occurred')
        if any(p.grad is not None for n,p in model.named_parameters() if 'lora_' not in n):
            raise RuntimeError('A base weight received a gradient')
        model.save_pretrained(Path(folder)/'adapter')
        if not (Path(folder)/'adapter/adapter_model.safetensors').exists(): raise RuntimeError('Adapter was not saved')
        result=dict(status='passed',architecture='tiny random Gemma4Unified',optimizer_steps=3,
                    changed_adapter_tensors=changed,losses=losses,v6_12b_trained=False)
        print(json.dumps(result,indent=2))


if __name__=='__main__': main()
