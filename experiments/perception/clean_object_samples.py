"""Create object-only sample masks; never process or upload a full dataset.

Human arms and hands are excluded. Occluded task geometry is not reconstructed:
those examples are explicitly marked rejected for action-labelled training.
"""
import json
import argparse
from pathlib import Path
import shutil
import time

import cv2
import numpy as np
from PIL import Image, ImageDraw

from augment_backgrounds import JOB, Progress, background_image
from review_masks import SAMPLES, build_model, predict


FRUIT_BOXES = {
    'ep-00-frame-0000': [[212, 43, 263, 95], [266, 24, 321, 84], [310, 44, 364, 99],
        [215, 114, 272, 174], [363, 109, 427, 173], [186, 183, 239, 248]],
    'ep-00-frame-0150': [[212, 43, 263, 95], [266, 24, 321, 84], [310, 44, 364, 99],
        [215, 114, 272, 174], [365, 109, 428, 177], [186, 183, 239, 248]],
    'ep-06-frame-0000': [[182, 276, 237, 333], [345, 306, 417, 372]],
    'ep-12-frame-0000': [[202, 63, 259, 123], [253, 37, 309, 98], [299, 62, 354, 124],
        [389, 139, 448, 211], [374, 234, 431, 296], [185, 231, 236, 300]],
    'ep-19-frame-0000': [[219, 28, 269, 95], [267, 41, 325, 99], [316, 52, 375, 111],
        [361, 133, 424, 196], [353, 219, 407, 282], [184, 231, 231, 281]],
    'ep-19-frame-0786': [],
}

# These objects are all on/in front of the work surface. No people are included.
TABLE_OBJECTS = [
    ('blue_base', [172, 375, 495, 480], [[205, 414], [378, 414]]),
    ('white_power_supply', [0, 369, 79, 461], [[24, 393]]),
    ('black_tray', [0, 409, 207, 480], [[97, 455]]),
    ('blue_front_tray', [202, 405, 391, 480], [[315, 469], [240, 455]]),
    ('yellow_front_fruit_1', [238, 408, 299, 465], [[271, 435]]),
    ('yellow_front_fruit_2', [280, 416, 353, 469], [[316, 447]]),
    ('red_tray', [400, 420, 625, 480], [[534, 460]]),
    ('phone', [350, 331, 562, 382], [[455, 361]]),
    ('white_platform', [337, 359, 566, 416], [[449, 390]]),
    ('tree_mount', [245, 338, 393, 427], [[292, 377], [335, 399]]),
]

# Hand-traced sample-only tube corridors. An unconstrained Hough detector can
# mistake pale skin or room edges for tubing. These are review annotations,
# not a filter that has been applied to the full recordings.
TUBE_POLYGONS = {
    'ep-00-frame-0150': [[0,310],[165,211],[309,109],[325,97],[335,93],
        [343,93],[349,100],[344,108],[335,112],[327,115],[320,120],[172,224],[0,326]],
    'ep-12-frame-0000': [[0,232],[81,204],[196,179],[290,156],[300,155],
        [308,161],[305,168],[294,172],[199,193],[85,217],[0,248]],
    'ep-19-frame-0000': [[0,284],[98,237],[228,183],[306,154],[319,153],
        [328,156],[333,166],[324,172],[310,169],[234,196],[105,251],[0,301]],
}

# Visible opaque tool faces/markers traced on these sample frames. Human-part
# masks sometimes include a held object, so subtraction must not erase a clear
# fiducial or tool face. These restore SOURCE pixels, not generated geometry.
VISIBLE_TOOL_POLYGONS = {
    'ep-00-frame-0000': [[0,77],[46,66],[86,63],[100,69],[113,62],[122,64],
        [128,61],[136,64],[143,64],[151,68],[160,66],[166,74],[167,87],
        [164,100],[157,108],[149,106],[141,109],[134,109],[127,108],
        [121,111],[113,108],[108,111],[104,123],[0,143]],
    'ep-00-frame-0150': [[231,115],[247,111],[240,71],[285,67],[298,84],
        [307,114],[359,117],[363,111],[375,113],[383,118],[388,127],
        [386,142],[382,149],[366,151],[360,159],[246,162],[233,158],
        [221,153],[218,139]],
    'ep-12-frame-0000': [[136,125],[219,123],[220,133],[320,132],[321,144],
        [370,143],[378,149],[378,175],[370,184],[322,186],[320,205],
        [220,210],[138,210]],
    'ep-19-frame-0000': [[165,110],[260,109],[262,135],[361,137],[361,149],
        [369,149],[375,149],[380,149],[384,147],[389,149],[393,151],
        [402,151],[405,155],[411,153],[418,158],[418,179],[415,190],
        [411,195],[402,196],[398,197],[390,196],[383,196],[377,194],
        [370,195],[361,196],[360,209],[263,207],[259,194],[175,195],[170,186]],
}

ASSESSMENTS = {
    'ep-00-frame-0000': {'status': 'candidate', 'note': 'No large hand across the board. Inspect the cup and fruit edges.'},
    'ep-00-frame-0150': {'status': 'occlusion_review', 'note': 'The large operating hand overlaps the tool area. Removing it cannot reveal hidden source pixels.'},
    'ep-06-frame-0000': {'status': 'reject_occluded', 'note': 'A large hand covers the board and fruit. Exclude this frame rather than invent the hidden task scene.'},
    'ep-12-frame-0000': {'status': 'occlusion_review', 'note': 'Fingers touch and partly cover the tool body. Inspect the exposed tool silhouette before accepting.'},
    'ep-19-frame-0000': {'status': 'occlusion_review', 'note': 'Fingers hold the rear of the tool. No hidden geometry has been reconstructed.'},
    'ep-19-frame-0786': {'status': 'candidate', 'note': 'Empty board. The supporting arms and hands should disappear outside the board and hardware.'},
}


def annotations_for(name):
    old = SAMPLES[name]
    entries = []
    human_negatives = [[535, 145], [530, 320], [145, 355], [70, 190]]
    for label, box, positive, negative in old:
        if label not in ('board', 'tool'):
            continue
        extra_negative = human_negatives
        if name == 'ep-06-frame-0000':
            extra_negative = [*human_negatives, [280, 100]]
        if label == 'tool':
            # Keep negatives outside the actual tool body.
            extra_negative = [[535, 145], [530, 320], [145, 355]]
        entries.append((label, box, positive, [*negative, *extra_negative]))
    for i, box in enumerate(FRUIT_BOXES[name]):
        x1, y1, x2, y2 = box
        entries.append((f'fruit_{i}', box, [[(x1+x2)//2, (y1+y2)//2]], [[535, 145]]))
    for label, box, points in TABLE_OBJECTS:
        entries.append((label, box, points, [[530, 310], [150, 355]]))
    return entries


def clean_part(part):
    # Keep actual object silhouettes. Convex hulls would reintroduce human arms
    # or other background into concavities and object occlusions.
    contours, _ = cv2.findContours(part, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    output = np.zeros_like(part)
    for contour in contours:
        if cv2.contourArea(contour) > 25:
            cv2.drawContours(output, [contour], -1, 255, cv2.FILLED)
    return output


def object_only_mask(objects, rgb, name):
    mask = np.zeros((480, 640), np.uint8)
    boxes = {entry[0]: entry[1] for entry in annotations_for(name)}
    for label, part in objects.items():
        if label in ('phone', 'white_platform', 'white_power_supply'):
            continue
        part = clean_part(part)
        if label == 'tool' and name == 'ep-00-frame-0000':
            part = np.zeros_like(part)
            cv2.fillPoly(part,[np.array(VISIBLE_TOOL_POLYGONS[name],np.int32)],255)
        if label not in ('board', 'tool'):
            x1,y1,x2,y2 = boxes[label]
            bounded = np.zeros_like(part)
            bounded[y1:y2,x1:x2] = part[y1:y2,x1:x2]
            part = bounded
        if label == 'board':
            # Fill enclosed holes in the board's material (e.g. behind fruit)
            # but never bridge an open human occlusion with a convex hull.
            mask = cv2.bitwise_or(mask, part)
        else:
            mask = cv2.bitwise_or(mask, part)
    # Explicitly remove the human parts identified during the preceding review.
    # Any resulting task-object occlusion remains a rejection, never inpainted.
    with np.load(JOB/'review_v2'/f'{name}-objects.npz') as old:
        for key in ('left_arm','right_arm','upper_hand'):
            if key in old:
                mask[old[key] > 0] = 0
    if name in VISIBLE_TOOL_POLYGONS:
        cv2.fillPoly(mask,[np.array(VISIBLE_TOOL_POLYGONS[name],np.int32)],255)
    # Restore only the annotated physical tubing, not diagonal skin highlights.
    if name in TUBE_POLYGONS:
        cv2.fillPoly(mask,[np.array(TUBE_POLYGONS[name],np.int32)],255)
    # A one-pixel outer blend, rather than broad protective bands.
    distance = cv2.distanceTransform(255-mask, cv2.DIST_L2, 3)
    return np.clip(1-distance/1.5, 0, 1).astype(np.float32)


def main(recompose=False):
    folder = JOB / 'review_v3'
    folder.mkdir(exist_ok=True)
    progress = Progress()
    progress.state.update(status='Refining samples', phase='Removing human arms from object-only sample masks', percent=3)
    progress.state['method'] = 'SAMPLE ONLY: board, individual fruit, suction tool and tabletop objects. Arms and hands are excluded; occluded task frames are flagged.'
    progress.event('Creating six object-only samples. No full-dataset filtering or uploading will run.')
    if not recompose:
        model, processor, device = build_model()
    report = []
    canvas = Image.new('RGB',(1920, len(SAMPLES)*510),(15,23,24))
    draw = ImageDraw.Draw(canvas)
    for i, name in enumerate(SAMPLES):
        started = time.monotonic()
        source = JOB / 'review_v2' / f'{name}.png'
        shutil.copyfile(source, folder / f'{name}.png')
        rgb = np.asarray(Image.open(source).convert('RGB')).copy()
        annotations = annotations_for(name)
        if recompose:
            with np.load(folder/f'{name}-objects.npz') as cached:
                objects = {key:cached[key] for key in cached.files}
        else:
            objects = predict(model, processor, device, rgb, annotations)
        mask = object_only_mask(objects, rgb, name)
        background = background_image(JOB/'backgrounds/lab.png',i)
        composite = np.rint(rgb*mask[...,None] + background*(1-mask[...,None])).astype(np.uint8)
        overlay = rgb.copy()
        replace = mask < .1
        overlay[replace] = (overlay[replace]*.25 + np.array([45,205,155])*.75).astype(np.uint8)
        Image.fromarray(composite).save(folder/f'{name}-composite.jpg',quality=94)
        Image.fromarray(overlay).save(folder/f'{name}-overlay.jpg',quality=94)
        Image.fromarray((mask*255).astype(np.uint8)).save(folder/f'{name}-keep.png')
        cutout = np.dstack([rgb,(mask*255).astype(np.uint8)])
        Image.fromarray(cutout).save(folder/f'{name}-cutout.png')
        np.savez_compressed(folder/f'{name}-objects.npz',**objects)
        for col, image in enumerate([rgb,overlay,composite]):
            canvas.paste(Image.fromarray(image),(col*640,i*510))
            draw.text((col*640+10,i*510+487),name+[' / original',' / replaceable region',' / object-only candidate'][col],fill='white')
        item={'frame':name, **ASSESSMENTS[name], 'replaced_fraction':float(1-mask.mean()),
              'seconds':time.monotonic()-started}
        report.append(item)
        progress.state['preview']={'original':f'review_v3/{name}.png','augmented':f'review_v3/{name}-composite.jpg',
            'mask':f'review_v3/{name}-overlay.jpg','updated_at':str(time.time()),
            'caption':f'OBJECT-ONLY SAMPLE: {name}. {item["note"]}'}
        progress.state['percent']=3+5*(i+1)/len(SAMPLES)
        progress.event(f'Object-only sample {i+1}/6: {name}, {1-mask.mean():.1%} background, {item["status"]}.')
    canvas.save(folder/'comparison.jpg',quality=93)
    shutil.copyfile(Path(__file__).with_name('object_sample_review.html'),folder/'index.html')
    (folder/'evaluation.json').write_text(json.dumps({'status':'sample_review_only','full_dataset_started':False,
        'people_policy':'remove arms/hands/people; reject occluded task geometry rather than inpaint it',
        'samples':report},indent=2))
    (folder/'annotations.json').write_text(json.dumps({name:annotations_for(name) for name in SAMPLES},indent=2))
    progress.state.update(status='Object-only samples ready',phase='Review six cleaner samples before any full run',percent=8)
    progress.event('Object-only candidates ready. Inspect review_v3; occlusion-marked frames are not approved training data.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--recompose',action='store_true',help='Use cached sample object masks; no model inference.')
    main(recompose=parser.parse_args().recompose)
