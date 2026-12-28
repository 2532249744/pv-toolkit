"""Portable PV Toolkit director. Run python pv.py -h for available commands."""
import argparse
import json
from pathlib import Path
import sys

from pv_director import __version__, pv_oner, pv_sight
from pv_director import plan, pv_acting, pv_coach, pv_face_trace


def parser():
    p = argparse.ArgumentParser(description='PV 导演工具 · 从分镜计划到画面复盘与离线剪辑', allow_abbrev=False)
    p.add_argument('--version', action='version', version=__version__)
    sub = p.add_subparsers(dest='cmd', required=True)
    sub.add_parser('schema', help='列出计划字段、表情通道、机位和剪辑选项')
    sub.add_parser('cards', help='列出表演意图和指导卡')
    pv_oner.register(sub)
    pv_sight.register(sub)
    for cmd, help_text in [
            ('compile', '编译表演轨并另存时间线'),
            ('trace', '追溯指定源帧的表情叠加与限幅'),
            ('coach', '从指定关注点检查整段表演的配合'),
            ('edit', '生成并回验新目录中的 Kdenlive 离线工程'),
            ('frames', '检查工程下 frames 目录的 16 位 RGBA PNG 序列'),
            ('encode', '列出无声视频编码计划，指定 --execute 才执行')]:
        q = sub.add_parser(cmd, help=help_text, allow_abbrev=False)
        q.add_argument('plan', type=Path, help='pv-film-1 演出计划 JSON')
        if cmd in ('trace', 'coach'):
            q.add_argument('--frame', type=int, required=True, help='源帧，从 1 起算')
        if cmd in ('edit', 'compile', 'trace', 'coach'):
            q.add_argument('--out', type=Path, required=cmd in ('edit','compile'),
                           help='全新目录' if cmd == 'edit' else '另存新 JSON 文件')
        if cmd == 'edit':
            q.add_argument('--foley', action='store_true', help='按计划生成本地拟音 WAV')
        if cmd == 'coach':
            q.add_argument('--intent', help='表演意图 ID 或中文名')
            q.add_argument('--focus', choices=('eyes','mouth','body','camera'), default='eyes')
            q.add_argument('--dialogue', action='store_true', help='保护对白口型')
            q.add_argument('--locked', action='store_true', help='锁定机位和剪点')
            q.add_argument('--before', type=Path, help='同帧上一次的 coach JSON')
        if cmd in ('frames', 'encode'):
            q.add_argument('directory', type=Path, help='包含 frames 子目录的工程目录')
        if cmd == 'encode':
            q.add_argument('--execute', action='store_true', help='确认帧序列完整后编码 film.mp4')
    check = sub.add_parser('verify', help='用 assembly.json 复核 edit.kdenlive')
    check.add_argument('directory', type=Path)
    return p


def run(a):
    if a.cmd == 'sight':
        return pv_sight.run(a)
    if a.cmd == 'oner':
        return pv_oner.run(a)
    if a.cmd == 'cards':
        return plan.read(plan.HOME / 'guides/cards.json')['cards']
    if a.cmd == 'schema':
        from pv_director import assembly, soundtrack, post
        return dict(pv_acting.catalog(), fields=sorted(plan.KEYS), format=plan.FORMAT,
                    segment_kinds=plan.KINDS, expressions=pv_face_trace._BASE,
                    assembly=assembly.SCHEMA, soundtrack=soundtrack.SCHEMA, post=post.SCHEMA)
    if a.cmd == 'verify':
        from pv_director import assembly
        d = plan.local(a.directory)
        return assembly.verify(d / 'edit.kdenlive', plan.read(d / 'assembly.json'))

    source = plan.local(a.plan)
    doc = plan.read(source)
    if a.cmd == 'edit':
        from pv_director import editor
        return editor.build(doc, source.parent, a.out, a.foley)
    if a.cmd in ('frames', 'encode'):
        from pv_director import frames, encode
        d = plan.local(a.directory)
        meta = plan.metadata(doc)
        if a.cmd == 'frames' or a.execute:
            report = frames.status(d, meta)
            if a.cmd == 'frames' or not report['complete']:
                return dict(report, ok=report['complete'])
        return encode.run(d, meta, execute=a.execute)
    if a.out:
        plan.require(a.out.suffix.lower()=='.json', '请指定新的 .json 文件。')
    if a.cmd == 'compile':
        live = plan.compile_plan(doc)
        plan.save(a.out, live)
        return dict(ok=True, out=str(a.out), frames=live['frames'], report=live.get('performance_report'))
    plan.validate(doc)
    if a.cmd == 'trace':
        result = pv_face_trace.trace(doc, a.frame)
    else:
        result = pv_coach.advise(doc, a.frame, intent=a.intent, focus=a.focus,
                                dialogue=a.dialogue, locked=a.locked,
                                previous=plan.read(a.before) if a.before else None)
    if a.out:
        plan.save(a.out, result)
    return result


def main(args):
    if args[:1] == ['film']:
        args = args[1:]
    a = parser().parse_args(args)
    try:
        result = run(a)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return int(isinstance(result, dict) and result.get('ok') is False)
    except (OSError, ImportError, ValueError, TypeError, LookupError, RuntimeError,
            AttributeError, OverflowError, ArithmeticError) as exc:
        print(json.dumps(dict(ok=False, error=str(exc)), ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
