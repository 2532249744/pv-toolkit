"""PV5. Build editable, driver-bound EEVEE shading groups. Blender 5.3."""
import bpy as b
from collections import defaultdict

def prop(master,name,value,desc,high=1.0):
    master[name]=float(value)
    master.id_properties_ui(name).update(min=0.,max=float(high),default=float(value),description=desc)

def drive(socket,master,key):
    d=socket.driver_add('default_value').driver
    d.type='AVERAGE'
    v=d.variables.new()
    v.type='SINGLE_PROP'
    v.targets[0].id=master
    v.targets[0].data_path='["'+key+'"]'

def connect(tree,pin,x):
    if isinstance(x,b.types.NodeSocket):tree.links.new(x,pin)
    else:pin.default_value=x

def layout(tree,out):
    deps=defaultdict(list)
    for l in tree.links:deps[l.to_node].append(l.from_node)
    dist={}
    def visit(n,d):
        if dist.get(n,-1)>=d:return
        dist[n]=d
        for v in deps[n]:visit(v,d+1)
    visit(out,0)
    cols=defaultdict(list)
    for n,d in dist.items():cols[d].append(n)
    for i,items in cols.items():
        y=0
        for n in items:
            tall=n.type in ('GROUP','TEX_NOISE','TEX_COORD','NEW_GEOMETRY')
            for q in n.outputs:
                if not q.is_linked:q.hide=True
            n.location=(-236*i,y)
            n.width=189
            y-=max(230,100+31*sum(1 for q in n.inputs if q.enabled)+28*sum(1 for q in n.outputs if q.is_linked))+(130 if tall else 22)
            n.select=False
