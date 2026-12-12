import json
import base64
from io import BytesIO
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import httpx
from PIL import Image, ImageDraw
from beta.image_beta import render, load_edit_mask
from beta.image_context import choose_reference, image_edit_prompt, reference_candidates


class ImageReferenceTests(unittest.IsolatedAsyncioTestCase):
    def test_camera_distance_followups_request_a_wider_composition(self):
        for prompt in ('go back even farther','zoom out','make it 9ft away back'):
            with self.subTest(prompt=prompt):
                expanded=image_edit_prompt(prompt,[])
                self.assertIn('make the subject smaller in frame',expanded)
                self.assertTrue(expanded.endswith(prompt))
        self.assertEqual(image_edit_prompt('go back to the previous answer',[]),'go back to the previous answer')
    def test_edit_followup_carries_forward_atmosphere_from_the_users_request(self):
        request='endulge ur self on having it having atmoshere of it being dark rainy and foggy'
        history=[dict(role='user',status='complete',text=request,attachments=[]),
                 dict(role='assistant',status='complete',text='A description of the image.',attachments=[])]
        self.assertEqual(image_edit_prompt('make it with that then',history),request)
        self.assertEqual(image_edit_prompt('make him have black hair',history),'make him have black hair')

    async def test_new_scene_skips_history_and_variation_can_pick_an_older_image(self):
        images = [dict(id=color, name=f'{color}-robot.png', kind='image') for color in ('red', 'blue')]
        history = [dict(status='complete', role='user', text=f'The {item["id"]} robot.', attachments=[item])
                   for item in images]
        candidates = reference_candidates(history)
        engine = SimpleNamespace(url='http://localhost', headers={})
        answer = httpx.Response(200, request=httpx.Request('POST', engine.url),
                                json={'choices': [{'message': {'content': '2'}}]})
        with patch('beta.image_context.httpx.AsyncClient.post', return_value=answer) as model:
            self.assertIsNone(await choose_reference(
                engine, 'Can you make me a image of a sunset over a snowy forest?', history, candidates))
            model.assert_not_awaited()
            self.assertEqual(await choose_reference(
                engine, 'Make another like the red robot but riding a bike.', history, candidates), images[0])
            model.assert_awaited_once()


class ImageGenerationTests(unittest.TestCase):
    def test_brush_mask_preserves_unpainted_pixels_and_transparency_inside_its_bounds(self):
        class Pipeline:
            def __call__(self, prompt, num_inference_steps, image, width, height, strength=None):
                self.reference_size=image.size
                return SimpleNamespace(images=[Image.new('RGB',(width,height),'blue')])
        pipeline=Pipeline()
        mask_image=Image.new('RGBA',(80,60))
        brush=ImageDraw.Draw(mask_image)
        brush.ellipse((5,5,40,40),fill=(52,152,255,255))
        brush.ellipse((20,20,30,30),fill=(0,0,0,0))
        brush.ellipse((50,35,70,55),fill=(52,152,255,255))
        buffer=BytesIO()
        mask_image.save(buffer,format='PNG')
        mask='data:image/png;base64,'+base64.b64encode(buffer.getvalue()).decode()
        torch=SimpleNamespace(
            cuda=SimpleNamespace(is_available=lambda:True,empty_cache=lambda:None,get_device_name=lambda:'Fixture GPU'),
            inference_mode=lambda:lambda function:function)
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'source.png'
            output=Path(folder)/'output.png'
            Image.new('RGBA',(80,60),(255,0,0,140)).save(source)
            with patch.dict('sys.modules',{'torch':torch}):
                render('Change the painted parts',output,reference=source,mask=mask,resolution=512,
                       model='fixture/model',models={('fixture/model','stock','',True):pipeline})
            with Image.open(output) as result:
                mixed=0
                for y in range(60):
                    for x in range(80):
                        pixel=result.getpixel((x,y))
                        self.assertEqual(pixel[3],140)
                        if not mask_image.getpixel((x,y))[3]:
                            self.assertEqual(pixel,(255,0,0,140))
                        elif 0<pixel[2]<255:
                            mixed+=1
                self.assertGreater(mixed,0)
                self.assertEqual(result.getpixel((58,42)),(0,0,255,140))
            self.assertEqual(pipeline.reference_size,(512,384))

    def test_empty_and_invalid_masks_are_rejected(self):
        buffer=BytesIO()
        Image.new('RGBA',(20,20)).save(buffer,format='PNG')
        empty='data:image/png;base64,'+base64.b64encode(buffer.getvalue()).decode()
        for value in (empty,'not an image','data:image/png;base64,!!'):
            with self.subTest(value=value[:30]),self.assertRaises(ValueError):
                load_edit_mask(value)

    def test_selected_area_preserves_every_pixel_outside_it_and_reports_progress(self):
        observed = []

        class Pipeline:
            def __call__(self, prompt, num_inference_steps, image, width, height,
                         strength=None, callback_on_step_end=None):
                self.reference_size = image.size
                for index in range(num_inference_steps):
                    callback_on_step_end(self, index, None, {})
                    observed.append(json.loads(preview.read_text()))
                return SimpleNamespace(images=[Image.new('RGB', (width, height), 'blue')])

        pipeline = Pipeline()
        torch = SimpleNamespace(
            cuda=SimpleNamespace(is_available=lambda: True, empty_cache=lambda: None,
                                 get_device_name=lambda: 'Fixture GPU'),
            inference_mode=lambda: lambda function: function)
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'reference.png'
            output = Path(folder) / 'output.png'
            preview = Path(folder) / 'preview.json'
            Image.new('RGB', (200, 100), 'red').save(source)
            with patch.dict('sys.modules', {'torch': torch}):
                render('Change the selected area', output, reference=source, preview=preview,
                       resolution=512, steps=4, region=(.25, .2, .5, .6), model='fixture/model',
                       models={('fixture/model', 'stock', '', True): pipeline})
            with Image.open(output) as result:
                self.assertEqual(result.size, (200, 100))
                for y in range(100):
                    for x in range(200):
                        expected = (0, 0, 255) if 50 <= x < 150 and 20 <= y < 80 else (255, 0, 0)
                        self.assertEqual(result.getpixel((x, y)), expected)
            self.assertEqual(pipeline.reference_size, (512, 320))
            self.assertEqual([data['step'] for data in observed], [1, 2, 3, 4])
            self.assertEqual(observed[-1]['phase'], 'saving')
            self.assertEqual(json.loads(preview.read_text())['phase'], 'complete')


if __name__ == '__main__':
    unittest.main()
