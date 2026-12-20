"""Build paired conditioning files, a local viewer and reprojection diagnostics."""
import argparse, colorsys, io, json, base64, random, sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageOps, ImageDraw, ImageFont
from geometry import Camera, vector, iou

ROOT=Path(__file__).resolve().parent

def dumps(data,pretty=False):
    return json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2 if pretty else None,
                      separators=None if pretty else (',',':'))

def load(path):
    raw=path.read_text(encoding='utf-8-sig').strip()
    if '<json>' in raw and not raw.startswith('{'):
        raw=raw.split('<json>',1)[1].split('</json>',1)[0]
    elif raw.startswith('```'): raw=raw.split('\n',1)[1].rsplit('```',1)[0]
    data=json.loads(raw)
    dumps(data)
    return data

def text(value,name):
    if not isinstance(value,str) or not value.strip(): raise ValueError('Missing '+name)
    return value

def bounds(v,visible=False):
    a=vector(v,4,'box_2d')
    if np.any(a[:2]>=a[2:]) or (visible and (min(a)<0 or max(a)>1000)):
        raise ValueError('Invalid rectangle '+str(v))
    return a

def palette(count,seed):
    colors=['#007DB2','#D85A10','#009577','#A44983','#DCAA11','#5A54B5','#9BBF33','#DC3A58']
    for i in range(len(colors),count):
        colors.append('#%02X%02X%02X'%tuple(round(c*255) for c in colorsys.hsv_to_rgb((i*.618)%1,.62,.84)))
    random.Random(seed).shuffle(colors)
    return colors[:count]

def legacy(data):
    return data.get('schema') in ('scene-plan/3','scene-plan/4','scene-plan/4.1')

def audit(data,cam,args):
    if not isinstance(data['objects'],list): raise ValueError('objects must be an array')
    keys=[text(o['key'],'key') for o in data['objects']]
    if len(set(keys))!=len(keys): raise ValueError('Object keys must be unique')
    items=[]; records={}; warnings=[]
    for o in data['objects']:
        key=o['key']
        try:
            obs=bounds(o['box_2d'],True)
            vis=o.get('visibility',{})
            am=o.get('amodal_box_2d',vis.get('amodal_box_2d'))
            if am is not None: am=bounds(am)
            if o.get('support','none') not in keys+['wall','none','ground','ceiling'] or o.get('support')==key:
                raise ValueError('Unknown or circular support')
            for field in ['metric_confidence','layout_confidence','confidence']:
                if field in o and not 0<=o[field]<=1: raise ValueError(field+' outside 0..1')
            if not legacy(data):
                if o['geometry_type'] not in ('metric','extent','proxy','planar','surface'): raise ValueError('Unknown geometry_type')
                if o['geometry_scope'] not in ('complete','visible_segment'): raise ValueError('Unknown geometry_scope')
                for field in ['metric_confidence','layout_confidence','support','amodal_box_2d','truncated']:
                    if field not in o: raise ValueError('Missing '+field)
            geo=cam.box(o)
            rec=records[key]={'visible_box':obs.tolist(),'flags':[]}
            if geo is None and not legacy(data):
                raise ValueError('Provide complete, segment or proxy geometry')
            if geo is None:
                rec['flags'].append('missing_3d_excluded_from_all_conditions'); continue
            raw=geo['bounds']; clipped=np.clip(raw,0,1000)
            if any(clipped[:2]>=clipped[2:]): raise ValueError('3D projection outside the image despite visible annotation')
            scope=o.get('geometry_scope','visible_segment' if o.get('visible_trunk') or o.get('segment') else 'complete')
            kind=o.get('geometry_type','unspecified')
            rec.update(scope=scope,geometry_type=kind,projected_box_2d=raw.round(2).tolist(),
                       projected_clipped=clipped.round(2).tolist(),visible_iou=iou(clipped,obs),
                       amodal_iou=None if geo['near'] else iou(raw,am),near_clipped=geo['near'])
            flags=rec['flags']
            if scope=='complete' and kind!='proxy' and o.get('truncated') and am is not None and np.all((am>=0)&(am<=1000)):
                flags.append('inspect_truncation')
            if geo['near']: flags.append('crosses_near_plane')
            if rec['visible_iou']<args.iou: flags.append('inspect_visible_overlap')
            if rec['amodal_iou'] is not None and rec['amodal_iou']<args.iou: flags.append('inspect_amodal_overlap')
            if am is not None and (any(am[:2]>obs[:2]+2) or any(am[2:]<obs[2:]-2)): flags.append('amodal_does_not_cover_visible')
            if o.get('support')=='ground' and cam.height is not None and scope=='complete' and kind!='proxy':
                gap=float(cam.height-max(geo['corners']@cam.pose[:,1]))
                rec['ground_gap_m']=round(gap,4)
                if abs(gap)>max(.05,.08*geo['half'][2]*2): flags.append('inspect_ground_contact')
            if geo['near'] and args.boxes=='projected': flags.append('projected_bounds_sensitive_to_near_plane')
            rect=obs if args.boxes=='observed' else clipped
            if np.any(np.rint(rect[2:])<=np.rint(rect[:2])): flags.append('sub_grid_box')
            label=dict(id=key,label=text(o['category'],'category'),desc=text(o['description'],'description'))
            part=o.get('visible_trunk') or o.get('segment') or o
            geom={k:part[k] for k in ['center_m','size_m','rotation_deg','axes_camera'] if k in part}
            if 'rotation_deg' not in geom and 'axes_camera' not in geom:
                if not legacy(data): raise ValueError('Missing rotation_deg')
                geom['rotation_deg']=[part.get('heading_deg') or 0,0,0]
            items.append(dict(key=key,label=label,geom=geom,geo=geo,rect=rect,obs=obs))
        except (KeyError,ValueError,TypeError) as e:
            raise ValueError(f'{key}: {e}') from e
    for it in items:
        support=next(o.get('support') for o in data['objects'] if o['key']==it['key'])
        if support in keys:
            base=next((j['geo'] for j in items if j['key']==support),None)
            if base is not None:
                gap=float(min(base['corners']@cam.pose[:,1])-max(it['geo']['corners']@cam.pose[:,1]))
                rec=records[it['key']]
                rec['support_gap_m']=round(gap,4)
                if abs(gap)>max(.05,.16*it['geo']['half'][2]): rec['flags'].append('inspect_support_contact')
    for it,color in zip(items,palette(len(items),args.seed)):
        it['color']=color
        z=it['geo']['corners'][:,2]
        it['local_limits']=[max(.01,min(z)),max(z)]
        it['type']=records[it['key']]['geometry_type']
        records[it['key']].update(color=color,center_z=round(float(it['geo']['center'][2]),4))
    if items:
        limits=min(i['local_limits'][0] for i in items),max(i['local_limits'][1] for i in items)
        for it in items: it['z_limits']=limits
    if not items: warnings.append('No paired objects. Layout conditions are empty.')
    for k,r in records.items():
        warnings.extend(k+' / '+flag for flag in r['flags'])
    return items,dict(objects=records,warnings=warnings,paired_ids=[i['key'] for i in items],box_source=args.boxes,
                      seed=args.seed,grid=args.grid,iou_review_threshold=args.iou)

def scene_complexity(data):
    """Observed metadata stays outside the conditioning payloads."""
    from collections import Counter
    objects=data['objects']
    meta=dict(data.get('scene_complexity') or {})
    counts=Counter(o.get('geometry_type','unspecified') for o in objects)
    ranked=counts.most_common()
    dominant=None if not ranked else ('mixed' if len(ranked)>1 and ranked[0][1]==ranked[1][1] else ranked[0][0])
    meta.update(object_count=len(objects),geometry_counts=dict(counts),dominant_geometry=dominant,
                has_repeated_instances=len({o['category'].casefold() for o in objects})<len(objects),
                has_truncation=any(o.get('truncated',o.get('visibility',{}).get('truncated',False)) for o in objects),
                has_multiple_support_levels=any(o.get('support') in {j['key'] for j in objects} for o in objects))
    for name in ('visual_domain','depth_layers','has_occlusion','has_text','has_human_interaction','perspective','metric_scale_observable'):
        meta.setdefault(name,None)
    if meta['depth_layers'] is not None and (type(meta['depth_layers']) is not int or meta['depth_layers']<0):
        raise ValueError('depth_layers must be a nonnegative integer or null')
    for name,value in meta.items():
        if (name.startswith('has_') or name=='metric_scale_observable') and value is not None and type(value) is not bool:
            raise ValueError(name+' requires true, false or null')
    return meta

def conditions(data,items,mono=False):
    caption=text(data['prompt'],'prompt')
    labels=[it['label'] for it in items]
    cam=data['camera']
    camera={k:cam[k] for k in ['focal_px','pitch_down_deg','roll_deg','position_m']}
    image={k:data['image'][k] for k in ['width','height']}
    result={'A':caption,'B':dict(caption=caption,objects=labels),
            'C':dict(caption=caption,objects=[dict(it['label'],box_2d=it['rect'].round(2).tolist()) for it in items]),
            'D':dict(caption=caption,image=image,camera=camera,objects=[dict(it['label'],**it['geom']) for it in items])}
    for mode in 'EFGH':
        if mono and mode in 'EF':
            result[mode]=result['B']
            continue
        result[mode]=dict(caption=caption,bindings=[dict(it['label'],color=it['color']) for it in items])
    result['I']=dict(caption=caption,objects=[
        dict(entry,depth_z_m=it['geom']['center_m'][2])
        for entry,it in zip(result['C']['objects'],items)])
    result['J']=result['H']
    return result

def encoded(im):
    buf=io.BytesIO()
    im.save(buf,format='PNG')
    return 'data:image/png;base64,'+base64.b64encode(buf.getvalue()).decode()

def font(n):
    for path in ['arial.ttf','DejaVuSans.ttf','/System/Library/Fonts/Helvetica.ttc']:
        try: return ImageFont.truetype(path,n)
        except OSError: pass
    return ImageFont.load_default(size=n)

def diagnostic(cam,items,bg):
    im=bg.copy()
    draw=ImageDraw.Draw(im)
    thick=max(1,round(cam.w/500))
    for it in items:
        x,y,r,b=it['obs']*np.tile(cam.scale,2)
        draw.rectangle((x,y,r,b),outline='#FF7733',width=thick)
        cam.wire(draw,it['geo'],'#11384C',thick+2)
        cam.wire(draw,it['geo'],'#35E6FF',thick)
        label=it['key']
        face=font(max(12,cam.w//64))
        l,t,rr,bb=draw.textbbox((0,0),label,font=face)
        x=max(0,min(x,cam.w-rr-10)); y=max(0,y-bb-10)
        draw.rectangle((x,y,x+rr+10,y+bb+7),fill='#132537')
        draw.text((x+5,y+2),label,font=face,fill='white')
    return im

def build(args):
    data=load(args.scene)
    if 'k' in data and 'o' in data and 'objects' not in data:
        if not args.image: raise ValueError('Supply --image for compact input')
        from compact import dimensions, expand
        data,_=expand(data,dimensions(args.image))
    if not legacy(data):
        for field in ['ground','scene','camera_confidence']:
            if field not in data: raise ValueError('Missing '+field)
        if not 0<=data['camera_confidence']<=1: raise ValueError('Invalid camera_confidence')
        if len(data['objects'])>20: raise ValueError('Maximum of 20 objects')
    # Display raster only. Annotation coordinates stay in the supplied frame.
    w,h=data['image']['width'],data['image']['height']
    if min(w,h)<=0: raise ValueError('Image dimensions must be positive')
    display_width=args.width or max(1,round(w*min(1,1200/max(w,h))))
    cam=Camera(data,display_width)
    items,report=audit(data,cam,args)
    payload=conditions(data,items,mono=getattr(args,'mono_wire',False))
    report['scene_complexity']=scene_complexity(data)
    blank=Image.new('RGB',cam.size,'white')
    photo=None
    if args.image:
        with Image.open(args.image) as im:
            im=ImageOps.exif_transpose(im)
            if abs(im.width/im.height/(w/h)-1)>.005:
                raise ValueError('Image aspect ratio differs from JSON. Check orientation or crop.')
            photo=im.convert('RGB').resize(cam.size,Image.Resampling.LANCZOS)
    if args.overlay and photo is None: raise ValueError('--overlay requires --image PHOTO')
    out=args.out or args.scene.parent/(args.scene.stem+'_preview')
    out.mkdir(parents=True,exist_ok=True)
    cond=out/'conditions'; cond.mkdir(exist_ok=True)
    def write(path,s): path.write_text(s,encoding='utf-8')
    shading=not getattr(args,'flat_depth',False)
    mono=getattr(args,'mono_wire',False)
    report.update(depth_shading=shading,mono_wire=mono)
    def render(group,mode):
        return cam.render(group,'H' if mode=='J' else mode,args.grid,shading and mode!='J',mono)
    if (out/'scene.json').resolve()!=args.scene.resolve():
        write(out/'scene.json',dumps(data,True)+'\n')
    layers={}
    for mode,value in payload.items():
        suffix='.txt' if isinstance(value,str) else '.json'
        write(cond/(mode+suffix),value if isinstance(value,str) else dumps(value))
        if mode in 'EFGHJ':
            layer=render(items,mode)
            if mode in 'GH':
                colors={rgba[:3]:n for n,rgba in layer.getcolors(maxcolors=4096) or []} if mode=='G' else {}
                for item in items:
                    record=report['objects'][item['key']]
                    pixels=item['H_pixels'] if mode=='H' else colors.get(tuple(bytes.fromhex(item['color'][1:])),0)
                    record[mode+'_fill_pixels']=pixels
                    if not pixels:
                        flag=mode+'_no_visible_fill'
                        record['flags'].append(flag)
                        report['warnings'].append(item['key']+' / '+flag)
            layers[mode]=encoded(layer)

            Image.alpha_composite(blank.convert('RGBA'),layer).convert('RGB').save(cond/(mode+'.png'))
            if args.overlay:
                mix=layer.copy()
                mix.putalpha(layer.getchannel('A').point(lambda x:round(x*(.48 if mode in 'GHJ' else .92))))
                Image.alpha_composite(photo.convert('RGBA'),mix).convert('RGB').save(out/(mode+'.overlay.png'))
    clean={}
    write(out/'scene_complexity.json',dumps(report['scene_complexity'],True))
    for mode in 'EFGHIJ':
        ext='json'
        png=base64.b64encode((cond/(mode+'.png')).read_bytes()).decode('ascii') if mode!='I' else ''
        clean[mode]=dict(ext=ext,text=(cond/(mode+'.'+ext)).read_text(encoding='utf-8'),png=('data:image/png;base64,'+png) if png else None)
    clean_template=(ROOT/'inputs.html').read_text(encoding='utf-8')
    write(out/'model-inputs.html',clean_template.replace('/*INPUTS*/',dumps(clean).replace('<','\\u003c')))
    report['caption']=data['prompt']
    write(out/'checks.json',dumps(report,True))
    # Re-render subsets so hiding one type also uncovers the objects behind it.
    kinds=sorted(set(it['type'] for it in items))
    views={}
    for mask in range(1,2**len(kinds)+int(not kinds)):
        selected=[k for i,k in enumerate(kinds) if mask & (1<<i)]
        sub=[it for it in items if it['type'] in selected]
        layout=layers if len(sub)==len(items) else {
            mode:encoded(render(sub,mode)) for mode in 'EFGHJ'}
        diag=diagnostic(cam,sub,Image.new('RGBA',cam.size))
        views[','.join(selected)]=dict(layers=layout,diagnostic=encoded(diag))
    Image.alpha_composite((photo or blank).convert('RGBA'),diag).convert('RGB').save(out/'projection.png')
    bundle=dict(payload=payload,report=report,kinds=kinds,views=views,
                photo=encoded(photo) if photo else None,overlay=args.overlay)
    template=(ROOT/'viewer.html').read_text(encoding='utf-8')
    write(out/'index.html',template.replace('/*DATA*/',dumps(bundle).replace('<','\\u003c')))
    print(f"{len(items)} paired objects. {len(report['warnings'])} review flags. {out/'index.html'}")
    for warning in report['warnings']:print('  '+warning)
    return 1 if args.strict and report['warnings'] else 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('scene',type=Path)
    p.add_argument('--image',type=Path,help='Optional original photograph for inspection')
    p.add_argument('--out',type=Path,help='Output directory, defaults to a sibling of the JSON')
    p.add_argument('--width',type=int,help='Optional display raster width only')
    p.add_argument('--overlay',action='store_true',help='Start with photo overlays and export overlay PNGs')
    p.add_argument('--boxes',choices=['observed','projected'],default='observed',help='Source of C/E/G/I rectangles')
    p.add_argument('--seed',type=int,default=42,help='Shared layout palette seed')
    p.add_argument('--grid',action='store_true',help='Add a ground grid to F and H')
    p.add_argument('--iou',type=float,default=.5,help='Review threshold, not a correctness guarantee')
    p.add_argument('--flat-depth',action='store_true',help='Disable 3D depth tints while preserving occlusion')
    p.add_argument('--mono-wire',action='store_true',help='Black E/F outlines with object descriptions only')
    p.add_argument('--strict',action='store_true',help='Exit 1 on review flags after writing the report')
    args=p.parse_args()
    if args.width is not None and args.width<=0:p.error('Display width must be positive')
    if not 0<=args.iou<=1:p.error('IoU must be 0..1')
    try: return build(args)
    except (OSError,KeyError,TypeError,ValueError,IndexError,AttributeError,ArithmeticError) as e:
        print('Cannot build preview:',e,file=sys.stderr); return 2

if __name__=='__main__':
    sys.exit(main())