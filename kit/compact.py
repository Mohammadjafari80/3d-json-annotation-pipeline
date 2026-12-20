"""Expand compact model responses. Use the supplied image coordinate system."""
import math
from types import SimpleNamespace
from preview import Camera, audit, scene_complexity, text, vector, bounds

TYPES={'m':'metric','e':'extent','p':'proxy','l':'planar','s':'surface'}
META='visual_domain depth_layers has_occlusion has_text has_human_interaction perspective metric_scale_observable'.split()

def score(x):
    if type(x) not in (float,int) or not 0<=x<=1:
        raise ValueError('Score must be between zero and one')
    return round(x,2)

def rounded(x,digits=3):
    if type(x) not in (int,float) or not math.isfinite(x):
        raise ValueError('Expected a finite number')
    # Preserve small displacements and thickness rather than rounding them to zero.
    y=round(x,max(digits,2-math.floor(math.log10(abs(x)))) if x else digits)
    return int(y) if y==int(y) else y

def rect(value,visible):
    if value is None and not visible:return None
    values=bounds(value,visible)
    result=values.round(1)
    if any(result[2:]<=result[:2]):result=values
    return [int(x) if x==int(x) else float(x) for x in result]

def expand(raw,dimensions):
    W,H=dimensions
    kind,setting,ground=raw['s']
    height,pitch,roll,focal,cc=raw['k']
    if kind not in ('graphic','indoor','outdoor'):raise ValueError('Invalid scene type')
    if not isinstance(raw['x'],list) or len(raw['x'])!=7:raise ValueError('x must have seven entries')
    meta=dict(zip(META,raw['x']))
    if meta['visual_domain'] not in (None,'photo','graphic','illustration','other'):raise ValueError('Invalid domain')
    if meta['perspective'] not in (None,'flat','weak','moderate','strong'):raise ValueError('Invalid perspective')
    if not isinstance(raw['o'],list) or len(raw['o'])>20:raise ValueError('Expected at most 20 objects')
    objs=[]
    camera=dict(position_m=None if height is None else [0,0,rounded(height)],
                pitch_down_deg=rounded(pitch,1),roll_deg=rounded(roll,1),
                focal_px=rounded(focal,2))
    data=dict(image=dict(width=W,height=H),prompt=text(raw['p'],'p'),scene=dict(type=kind,setting=text(setting,'setting')),
              ground=ground,camera=camera,camera_confidence=score(cc),scene_complexity=meta,
              notes=[text(raw['n'],'n')],objects=objs)
    for index,o in enumerate(raw['o'],1):
        code=o['g']
        if code not in TYPES:raise ValueError('Invalid geometry code')
        if any(type(o.get(k,False)) is not bool for k in ['f','v']):raise ValueError('Flags must be boolean')
        b=rect(o['b'],True)
        a=rect(o.get('a',None if o.get('f') else b),False)
        sal,mc,lc=map(score,o['q'])
        t=o.get('t')
        if t is not None:text(t,'text_content')
        r=o.get('r',[0,0,0])
        vector(r,3,'r')
        if 'z' in o:
            if 'm' in o or code!='l' or any(r) or pitch or roll:
                raise ValueError('z shorthand requires a front-facing planar element and level camera')
            z=o['z']
            if type(z) not in (float,int) or not z>0:raise ValueError('Invalid layer depth')
            l,top,right,bottom=a or b
            fx=camera['focal_px']
            m=[((l+right)/2000-.5)*W*z/fx,((top+bottom)/2000-.5)*H*z/fx,z+.00005,
               (right-l)*W*z/(1000*fx),.0001,(bottom-top)*H*z/(1000*fx)]
            m=[round(v,8) for v in m]
        else:
            vector(o['m'],6,'m')
            m=[rounded(v) for v in o['m']]
        u=o.get('u','none')
        if type(u) is int:u='o'+str(u)
        if not isinstance(u,str):raise ValueError('Invalid support')
        objs.append(dict(key=f'o{index}',category=text(o['c'],'category'),description=text(o['d'],'description'),
                         geometry_type=TYPES[code],geometry_scope='visible_segment' if o.get('v') else 'complete',
                         box_2d=b,amodal_box_2d=a,truncated=o.get('f',False),center_m=m[:3],size_m=m[3:],
                         rotation_deg=[rounded(v,1) for v in r],support=u,salience=sal,text_content=t,
                         metric_confidence=mc,layout_confidence=lc))
    data['scene_complexity']=scene_complexity(data)
    if any(o['text_content'] for o in objs):data['scene_complexity']['has_text']=True
    cam=Camera(data,W)
    _,report=audit(data,cam,SimpleNamespace(boxes='observed',iou=.5,seed=42,grid=False))
    return data,report


def dimensions(path):
    from PIL import Image
    with Image.open(path) as im:
        return im.size[::-1] if im.getexif().get(274) in (5,6,7,8) else im.size

def main():
    import argparse
    from pathlib import Path
    from preview import dumps,load
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('response',type=Path)
    cli.add_argument('--image',required=True,type=Path)
    cli.add_argument('--out',required=True,type=Path)
    args=cli.parse_args()
    try:
        if args.out.resolve() in {args.image.resolve(),args.response.resolve()}:
            raise ValueError('Choose a separate output file')
        data,report=expand(load(args.response),dimensions(args.image))
        args.out.parent.mkdir(parents=True,exist_ok=True)
        args.out.write_text(dumps(data,True)+'\n',encoding='utf8')
        for warning in report['warnings']: print(warning)
    except (OSError,KeyError,TypeError,IndexError,AttributeError,ValueError,ArithmeticError) as exc:
        cli.error(str(exc))

if __name__=='__main__':
    main()
