"""Review task-object masks on difficult source frames before rebuilding data."""
import json
import os
from pathlib import Path
import shutil
import time

os.environ['PYTORCH_ENABLE_MPS_FALLBACK'] = '1'
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['HF_DATASETS_OFFLINE'] = '1'

import cv2
import numpy as np
from PIL import Image, ImageDraw
import torch
from transformers import Sam2VideoModel, Sam2VideoProcessor

from augment_backgrounds import JOB, Progress, background_image, preview

# These are explicit object prompts, not colour-based background guesses.
# Each entry is (name, box, positive points, negative points).
SAMPLES = {
    'ep-00-frame-0000': [
        ('board', [185, 0, 480, 405], [[330, 180]], [[525, 140]]),
        ('tool', [0, 50, 225, 160], [[65, 100]], [[100, 25]]),
        ('left_arm', [70, 220, 280, 410], [[185, 330]], [[60, 170], [330, 180]]),
        ('right_arm', [355, 245, 640, 365], [[530, 305]], [[530, 145], [330, 180]]),
    ],
    'ep-00-frame-0150': [
        ('board', [185, 0, 480, 405], [[330, 230]], [[525, 140]]),
        ('tool', [215, 55, 410, 175], [[290, 120]], [[530, 150]]),
        ('upper_hand', [0, 0, 250, 285], [[100, 100]], [[65, 340]]),
        ('left_arm', [80, 260, 285, 420], [[180, 335]], [[60, 200], [330, 220]]),
        ('right_arm', [355, 245, 640, 365], [[530, 305]], [[530, 145], [330, 220]]),
    ],
    'ep-06-frame-0000': [
        ('board', [175, 0, 485, 405], [[300, 290]], [[530, 160], [290, 100]]),
        ('upper_hand', [0, 0, 455, 290], [[280, 100]], [[530, 160], [310, 340]]),
        ('left_arm', [30, 320, 280, 430], [[160, 375]], [[70, 180], [330, 280]]),
        ('right_arm', [350, 290, 640, 395], [[505, 350]], [[520, 160], [320, 250]]),
    ],
    'ep-12-frame-0000': [
        ('board', [170, 0, 480, 410], [[330, 260]], [[530, 140]]),
        ('tool', [0, 105, 400, 245], [[235, 180]], [[530, 140]]),
        ('upper_hand', [0, 25, 180, 290], [[70, 95], [80, 255]], [[70, 350], [350, 80]]),
        ('left_arm', [70, 305, 290, 435], [[170, 375]], [[70, 200], [350, 270]]),
        ('right_arm', [350, 280, 640, 405], [[530, 350]], [[535, 150], [330, 250]]),
    ],
    'ep-19-frame-0000': [
        ('board', [175, 0, 485, 410], [[330, 260]], [[530, 140]]),
        ('tool', [0, 100, 405, 240], [[275, 175]], [[530, 140]]),
        ('upper_hand', [0, 0, 190, 295], [[65, 70], [60, 240]], [[70, 340], [350, 80]]),
        ('left_arm', [75, 310, 290, 435], [[175, 375]], [[75, 195], [350, 270]]),
        ('right_arm', [350, 285, 640, 405], [[530, 350]], [[535, 150], [330, 250]]),
    ],
    'ep-19-frame-0786': [
        ('board', [175, 0, 485, 410], [[330, 210]], [[530, 140]]),
        ('tool', [0, 335, 195, 480], [[70, 415]], [[300, 200]]),
        ('left_arm', [70, 280, 290, 430], [[175, 360]], [[70, 170], [340, 210]]),
        ('right_arm', [350, 285, 640, 405], [[530, 350]], [[535, 150], [330, 210]]),
    ],
}


def build_model():
    device = 'mps' if torch.backends.mps.is_available() else 'cpu'
    path = JOB / 'models/sam2'
    print('Loading SAM 2.1 tiny on', device, flush=True)
    model = Sam2VideoModel.from_pretrained(path, local_files_only=True, attn_implementation='sdpa').to(device).eval()
    processor = Sam2VideoProcessor.from_pretrained(path, local_files_only=True)
    return model, processor, device


def predict(model, processor, device, rgb, annotations):
    state = processor.init_video_session(video=np.stack([rgb]), inference_device=device,
        inference_state_device='cpu', processing_device='cpu', video_storage_device='cpu')
    processor.add_inputs_to_inference_session(inference_session=state, frame_idx=0,
        obj_ids=list(range(1, len(annotations) + 1)),
        input_boxes=[[entry[1] for entry in annotations]],
        input_points=[[[*entry[2], *entry[3]] for entry in annotations]],
        input_labels=[[[*[1] * len(entry[2]), *[0] * len(entry[3])] for entry in annotations]])
    with torch.inference_mode():
        result = model(inference_session=state, frame_idx=0)
        masks = processor.post_process_masks([result.pred_masks], original_sizes=[[480, 640]], binarize=True)[0]
    masks = masks.detach().cpu().numpy().reshape(-1, 480, 640)
    return {entry[0]: masks[i].astype(np.uint8) * 255 for i, entry in enumerate(annotations)}


def compose_mask(objects, rgb=None):
    mask = np.zeros((480, 640), np.uint8)
    # Follow the work surface and the raised phone/platform near the tree base.
    cv2.fillPoly(mask, [np.array([[0, 375], [170, 375], [220, 345], [580, 345],
        [640, 375], [640, 480], [0, 480]], np.int32)], 255)
    for name, part in objects.items():
        if name in ('board', 'left_arm', 'right_arm', 'upper_hand'):
            contours, _ = cv2.findContours(part, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if contours:
                # Preserve occlusions and avoid holes through hands and wrists.
                substantial = [c for c in contours if cv2.contourArea(c) > 80]
                if substantial:
                    cv2.fillConvexPoly(mask, cv2.convexHull(np.concatenate(substantial)), 255)
        else:
            contours, _ = cv2.findContours(part, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if contours:
                # Tiny disconnected bright regions are not part of the tool.
                cv2.drawContours(mask, [max(contours, key=cv2.contourArea)], -1, 255, cv2.FILLED)
    if rgb is not None and 'tool' in objects:
        # SAM can miss a thin clear/white tube. Restore only long diagonal
        # evidence adjacent to the segmented tool, never global bright patches.
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
        white = ((hsv[..., 1] < 85) & (hsv[..., 2] > 155)).astype(np.uint8)
        tool = cv2.dilate(objects['tool'], np.ones((5, 5), np.uint8))
        # Restore long diagonal tubing whose anti-aliased pixels are disconnected.
        lines = cv2.HoughLinesP(white * 255, 1, np.pi / 180, 35, minLineLength=65, maxLineGap=14)
        distance = cv2.distanceTransform(255 - tool, cv2.DIST_L2, 3)
        if lines is not None:
            for x1, y1, x2, y2 in lines[:, 0]:
                dx, dy = int(x2 - x1), int(y2 - y1)
                if dx == 0:
                    continue
                slope = dy / dx
                if -.15 > slope > -3 and min(distance[y1, x1], distance[y2, x2]) < 25:
                    cv2.line(mask, (x1, y1), (x2, y2), 255, 5)
    mask = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    distance = cv2.distanceTransform(255 - mask, cv2.DIST_L2, 3)
    return np.clip(1 - distance / 2, 0, 1).astype(np.float32)


def main():
    progress = Progress()
    progress.state.update(status='Reviewing masks', phase='Checking SAM 2 object masks on difficult frames', percent=3)
    progress.event('Colour-based masking rejected. Reviewing board, tool and task-overlapping arm/hand object masks.')
    model, processor, device = build_model()
    folder = JOB / 'review_v2'
    canvas = Image.new('RGB', (1920, len(SAMPLES) * 510), (15, 23, 24))
    draw = ImageDraw.Draw(canvas)
    for i, (name, annotations) in enumerate(SAMPLES.items()):
        rgb = np.asarray(Image.open(folder / f'{name}.png').convert('RGB')).copy()
        started = time.monotonic()
        objects = predict(model, processor, device, rgb, annotations)
        mask = compose_mask(objects, rgb)
        bg = background_image(JOB / 'backgrounds/lab.png', i)
        output = np.rint(rgb * mask[..., None] + bg * (1 - mask[..., None])).astype(np.uint8)
        overlay = rgb.copy()
        replace = mask < .1
        overlay[replace] = (overlay[replace] * .3 + np.array([45, 205, 155]) * .7).astype(np.uint8)
        for col, image in enumerate([rgb, overlay, output]):
            canvas.paste(Image.fromarray(image), (col * 640, i * 510))
            draw.text((col * 640 + 10, i * 510 + 487), name + [' / original', ' / replaceable region', ' / composite'][col], fill='white')
        Image.fromarray(output).save(folder / f'{name}-composite.jpg', quality=92)
        Image.fromarray(overlay).save(folder / f'{name}-overlay.jpg', quality=92)
        Image.fromarray((mask * 255).astype(np.uint8)).save(folder / f'{name}-keep.png')
        np.savez_compressed(folder / f'{name}-objects.npz', **objects)
        progress.event(f'Review frame {i + 1}/{len(SAMPLES)}: {name}, {1 - mask.mean():.1%} replaced, {time.monotonic() - started:.1f}s.')
        preview(progress, rgb, output, mask, 100 + i, 0, float(1 - mask.mean()))
        progress.state['preview']['caption'] = f'SAM 2 review: {name}. Green is background. This candidate is not yet a rebuilt dataset.'
        progress.state['percent'] = 3 + 5 * (i + 1) / len(SAMPLES)
        progress.save(force=True)
    canvas.save(folder / 'sam2-review-refined.jpg', quality=92)
    shutil.copyfile(Path(__file__).with_name('sample_review.html'), folder / 'index.html')
    (folder / 'annotations.json').write_text(json.dumps(SAMPLES, indent=2))
    progress.event('Six difficult-frame SAM 2 candidates are ready for inspection; full regeneration has not started.')


if __name__ == '__main__':
    main()
