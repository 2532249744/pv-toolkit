"""Exercise the portable director with synthetic data only."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
DIRECTOR = ROOT / 'PV导演工具'
sys.path.insert(0, str(DIRECTOR))
from pv_director import assembly, editor, frames, plan, pv_acting, pv_camera
from pv_director import pv_coach, pv_face_trace, pv_oner, pv_sight


def png(width, height):
    def chunk(key, data):
        return (struct.pack('>I', len(data)) + key + data +
                struct.pack('>I', zlib.crc32(key + data)))

    row = b'\0' + b'\x1a\x00\x36\x00\x58\x00\xff\xff' * width
    return (b'\x89PNG\r\n\x1a\n' +
            chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 16, 6, 0, 0, 0)) +
            chunk(b'IDAT', zlib.compress(row * height)) + chunk(b'IEND', b''))


class Planning(unittest.TestCase):
    def setUp(self):
        self.path = DIRECTOR / 'demo/plan.json'
        self.doc = plan.read(self.path)
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_compile_and_blink_protection(self):
        self.doc['face']['tracks'].update(blink_L=[dict(frame=90, value=1)],
                                          yaw=[dict(frame=90, value=.61)])
        baseline = deepcopy(self.doc)
        live = plan.compile_plan(self.doc)
        self.assertEqual(self.doc, baseline)
        curves = live['performance_tracks']
        self.assertEqual(len(curves), 45)
        self.assertEqual({len(v) for v in curves.values()}, {300})
        self.assertEqual(curves['yaw'][89], 0)
        self.assertEqual(curves, plan.compile_plan(self.doc)['performance_tracks'])

    def test_layer_attribution_and_protections(self):
        self.doc['expressions'] = {'01 嘴角':[[1,-.62]]}
        for side in ('L','R'):
            self.doc['face']['tracks']['corner_'+side] = [dict(frame=1,value=-.44)]
        trace = pv_face_trace.trace(self.doc, 90)
        self.assertTrue(any(i['region']=='嘴角' and len(i['channels'])>1 for i in trace['issues']))
        self.assertLess(trace['values']['corner_L'], -.44)
        self.assertEqual(trace['values']['01 嘴角'], -.62)
        advice = pv_coach.advise(self.doc, 90, intent='brake_hold_tears', locked=True, dialogue=True)
        self.assertIn('急停', advice['missing'])
        self.assertTrue(advice['locked'] and advice['dialogue'])
        self.assertFalse(advice['rendered'])
        self.doc['segments'] = [dict(clip='a',kind='run',start=1,end=120),
                                dict(clip='b',kind='stop',start=121,end=300)]
        self.assertFalse(pv_coach.advise(self.doc, 90, intent='brake_hold_tears')['missing'])

    def test_reference_ids_and_cameras(self):
        book = plan.read(DIRECTOR / 'guides/运镜指导.json')
        refs = {r['id'] for r in book['sources']}
        for card in book['guides'].values():
            self.assertTrue(set(card['sources']) <= refs)
            pv_camera.validate({'shots':[{'camera':card['camera']}]})
        for card in pv_coach.cards():
            result = pv_coach.advise(self.doc, 90, intent=card['id'])
            self.assertTrue(result['coordination']['next'])

    def test_oneshot_and_no_overwrite(self):
        for style in pv_oner.STYLES:
            out = self.root / (style + '.json')
            args = argparse.Namespace(plan=self.path, out=out, style=style)
            result = pv_oner.run(args)
            self.assertTrue(result['ok'], result)
            new = plan.read(out)
            self.assertEqual(len(new['shots']), 1)
            self.assertEqual(new['shots'][0]['end'], 300)
            self.assertEqual(new['segments'], self.doc['segments'])
            self.assertEqual(new['face'], self.doc['face'])
            with self.assertRaises(ValueError):
                pv_oner.run(args)

    def test_bad_boundaries(self):
        self.doc['shots'][1]['start'] += 1
        with self.assertRaises(ValueError):
            plan.compile_plan(self.doc)

    def test_edit_and_xml_audit(self):
        self.doc['soundtrack']['effects'] = [dict(kind=k, beat=2) for k in ('cloth','air')]
        out = self.root / 'offline'
        info = editor.build(self.doc, self.path.parent, out)
        self.assertTrue(info['ok'], info)
        self.assertEqual(info['foley']['planned'], 2)
        self.assertEqual(info['foley']['written'], 0)
        self.assertFalse(list(out.rglob('*.wav')))
        xml = out / 'edit.kdenlive'
        edited = xml.read_text('utf8').replace('film.mp4', 'unknown.mp4')
        xml.write_text(edited, encoding='utf8')
        self.assertFalse(assembly.verify(xml, plan.read(out / 'assembly.json'))['ok'])
        with self.assertRaises(ValueError):
            editor.build(self.doc, self.path.parent, out)

    def test_bad_frame_and_gap(self):
        seq = self.root / 'frames'
        seq.mkdir()
        data = png(48, 32)
        (seq / 'pv_000001.png').write_bytes(data)
        (seq / 'pv_000003.png').write_bytes(data[:-1]+b'\0')
        result = frames.status(self.root, dict(first=1, last=3, size=[48,32]))
        self.assertEqual(result['valid'], 1)
        self.assertEqual(result['damaged'], [3])
        self.assertEqual(result['missing'], [[2,3]])

    def test_sight(self):
        seq = self.root / 'seq'
        seq.mkdir()
        for f in range(1, 5):
            (seq / f'pv_{f:06d}.png').write_bytes(png(240, 136))
        boxes = self.root / 'boxes.json'
        plan.save(boxes, dict(boxes={'head':[.1,.1,.9,.9], 'mouth':[.4,.6,.6,.75]}))
        result = pv_sight.analyze(seq, regions=boxes, out=self.root/'review', fps=30,
                                  take='intimate', plan=self.path)
        report = plan.read(result['report'])
        self.assertEqual(report['count'], 4)
        self.assertEqual(report['mapping'], 'manual')
        self.assertTrue(report['plan_aligned'])
        self.assertTrue((self.root / 'review/运镜速查.html').is_file())
        self.assertNotIn('file://', Path(result['html']).read_text('utf8'))
        self.assertFalse(report['rendered'])


if __name__ == '__main__':
    unittest.main()
