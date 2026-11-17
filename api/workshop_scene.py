"""Finite declarative concept geometry. No code, URLs, files, textures or plugins."""
import copy
import hashlib
import json
import math
import re

VERSION = 'biggy.workshop.scene.v1'
DEPENDENCY = 'three-0.186.0-workshop-1'
LIMITS = dict(parts=64, triangles=8192, source_bytes=65536, message_bytes=100000,
              snapshot_bytes=2097152, image_pixels=2097152, jobs_per_owner=40,
              artifacts_per_job=12, storage_bytes=67108864, generation_tokens=1800,
              generation_seconds=90, active_per_owner=1, active_global=2, queue=0)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def vector(value, positive=False):
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError('Three coordinates required')
    if any(type(x) not in (int, float) or not math.isfinite(x) or abs(x) > 10000 or (positive and x <= 0) for x in value):
        raise ValueError('Coordinates outside finite bounds')
    return value


def validate(scene):
    if isinstance(scene,dict) and scene.get("schema")=="biggy.workshop.property.v1":
        from api.workshop_property import validate as validate_property
        return validate_property(scene)
    if not isinstance(scene, dict) or set(scene) != {'schema', 'units', 'parts'} or scene['schema'] != VERSION or scene['units'] not in ('mm', 'm'):
        raise ValueError('Exact versioned scene with explicit mm or m units required')
    if len(json.dumps(scene, allow_nan=False).encode()) > LIMITS['source_bytes']:
        raise ValueError('Scene byte quota exceeded')
    parts = scene['parts']
    if not isinstance(parts, list) or not 1 <= len(parts) <= LIMITS['parts']:
        raise ValueError('Part quota exceeded')
    names = set()
    for p in parts:
        if not isinstance(p, dict) or set(p) != {'name', 'shape', 'size', 'position', 'color', 'role'}:
            raise ValueError('Exact declarative part fields required')
        if not isinstance(p['name'], str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9 _-]{0,47}', p['name']) or p['name'] in names:
            raise ValueError('Unique bounded part name required')
        names.add(p['name'])
        if p['shape'] != 'box' or p['role'] not in ('part', 'roof'):
            raise ValueError('Only bounded box parts and roof roles supported')
        vector(p['size'], True); vector(p['position'])
        if not isinstance(p['color'], str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', p['color']):
            raise ValueError('Hex material color required')
    return copy.deepcopy(scene)


def part(name, size, position, color='#839ca8', role='part'):
    return dict(name=name, shape='box', size=size, position=position, color=color, role=role)


def fixture(name):
    if name=='property':
        from api.workshop_property import fixture as property_fixture
        return property_fixture()
    if name == 'machine':
        parts = [part('Base', [200,20,140],[0,10,0]), part('Left support',[20,120,30],[-70,80,0]),
                 part('Right support',[20,120,30],[70,80,0]), part('Cross beam',[160,20,30],[0,150,0]),
                 part('Head',[40,50,50],[0,115,0],'#d2ad72'), part('Work table',[100,15,80],[0,40,0])]
        units = 'mm'
    elif name == 'floor-plan':
        parts = [part('Floor',[6,.15,4],[0,-.075,0]),part('North wall',[6,2.7,.15],[0,1.35,-1.925]),
                 part('West wall',[.15,2.7,4],[-2.925,1.35,0]),part('East wall',[.15,2.7,4],[2.925,1.35,0]),
                 part('Table',[1.6,.8,.8],[.8,.4,.3],'#d2ad72'),part('Roof',[6,.15,4],[0,2.775,0],'#73848c','roof')]
        units = 'm'
    else:
        raise ValueError('Unknown fixture')
    return validate(dict(schema=VERSION, units=units, parts=parts))


def mesh(scene):
    scene = validate(scene)
    if scene.get('schema')=='biggy.workshop.property.v1':raise ValueError('STL is unavailable for imported GLB; export property archive to retain all geometry, materials and layers')
    scale = 1000 if scene['units'] == 'm' else 1
    triangles = []; bounds = [[float('inf')]*3, [float('-inf')]*3]
    faces = [(0,2,1),(0,3,2),(4,5,6),(4,6,7),(0,1,5),(0,5,4),(3,7,6),(3,6,2),(0,4,7),(0,7,3),(1,2,6),(1,6,5)]
    signs = [(-1,-1,-1),(1,-1,-1),(1,1,-1),(-1,1,-1),(-1,-1,1),(1,-1,1),(1,1,1),(-1,1,1)]
    for p in scene['parts']:
        points = [[(p['position'][i]+s[i]*p['size'][i]/2)*scale for i in range(3)] for s in signs]
        for pt in points:
            for i in range(3): bounds[0][i] = min(bounds[0][i],pt[i]); bounds[1][i] = max(bounds[1][i],pt[i])
        triangles.extend([[points[i] for i in f] for f in faces])
    return triangles, bounds, scale


def stl(scene):
    triangles, bounds, scale = mesh(scene)
    lines = ['solid workshop']
    for a,b,c in triangles:
        u=[b[i]-a[i] for i in range(3)]; v=[c[i]-a[i] for i in range(3)]
        n=[u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]]
        length=math.sqrt(sum(x*x for x in n))
        if length <= 0: raise ValueError('Degenerate face')
        lines += ['facet normal '+' '.join(str(x/length) for x in n),'outer loop']
        lines += ['vertex '+' '.join(str(x) for x in pt) for pt in (a,b,c)]
        lines += ['endloop','endfacet']
    data=('\n'.join(lines+['endsolid workshop'])+'\n').encode()
    manifest=dict(scene_sha256=digest(scene),dependency=DEPENDENCY,source_units=scene['units'],intended_units='mm',scale_factor=scale,
                  parts=[p['name'] for p in scene['parts']],bounds_mm=bounds,triangles=len(triangles),sha256=hashlib.sha256(data).hexdigest(),
                  checks={'finite':True,'nondegenerate':True,'each_box_watertight':True,'assembly_manifold':'not checked','intersections':'not checked'},
                  limitations='Concept mesh only. No CAD accuracy, wall thickness, tolerance, fit, material or manufacturing approval. STL itself has no units.')
    return data,manifest
