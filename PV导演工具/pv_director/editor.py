"""Build a local offline edit and compare the resulting XML with the decisions."""
from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location

from . import assembly, foley, post, soundtrack
from .plan import HOME, metadata, local, save, require


def _kcut():
    path = HOME.parent / '剪辑工具' / 'kcut.py'
    spec = spec_from_file_location('pv_kcut', path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def arrange(doc, base, kcut):
    meta = metadata(doc)
    job = deepcopy(doc)
    job.setdefault('assembly', {})
    edit = assembly.make(meta, job['assembly'])
    if 'soundtrack' in job:
        opts = job['soundtrack']
        soundtrack.resolve(opts, base)
        rate = edit['plan']['profile']['fps']
        result = soundtrack.analyze(opts, rate, edit['frames'], kcut.info)
        soundtrack.compose(meta, job, edit, result)
    if 'post' in job:
        edit['post'] = post.apply(edit, job['post'])
        edit['warnings'].extend(edit['post']['warnings'])
    return edit


def build(doc, base, output, make_foley=False):
    dest = local(output, False)
    require(not dest.exists(), '请指定新目录，避免覆盖已有剪辑。')
    kcut = _kcut()
    edit = arrange(doc, base, kcut)
    dest.mkdir(parents=True, exist_ok=False)
    pending = edit.get('sound', {}).get('foley', [])
    rate = edit['plan']['profile']['fps']
    sound = foley.materialize(dest, pending, rate, execute=make_foley)
    project = dest / 'edit.kdenlive'
    save(dest / 'assembly.json', edit)
    save(dest / 'edit.json', edit['plan'])
    kcut.build(dest / 'edit.json', project, offline=True)
    audit = assembly.verify(project, edit)
    save(dest / 'check.json', audit)
    return dict(ok=audit['ok'], project=str(project), frames=edit['frames'], foley=sound,
                warnings=edit['warnings'], audit=audit,
                next='把与计划同规格的完整无声 film.mp4 放在工程旁，再检查媒体链接和切点。')
