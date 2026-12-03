"""The same restrained color presets as the editor's CSS filters."""
import json
from pathlib import Path
PRESETS=json.loads((Path(__file__).resolve().parents[1]/'frontend'/'visual-effects.json').read_text())
def filters(style):
 cfg=PRESETS.get(style,{});out=[]
 for key,default in [('brightness',1),('contrast',1)]:
  value=cfg.get(key,default)
  if value!=default:
   expr=f'clip(val*{value}\\,0\\,255)' if key=='brightness' else f'clip((val-127.5)*{value}+127.5\\,0\\,255)'
   out.append('lutrgb='+':'.join(channel+"='"+expr+"'" for channel in ['r','g','b']))
 s=cfg.get('saturate',1)
 if s!=1:
  weights=[.2126,.7152,.0722];out.append('colorchannelmixer='+':'.join(a+b+'='+str((1-s)*weights[j]+(s if i==j else 0)) for i,a in enumerate('rgb') for j,b in enumerate('rgb')))
 q=cfg.get('sepia',0)
 if q:
  matrix=[[.393,.769,.189],[.349,.686,.168],[.272,.534,.131]];out.append('colorchannelmixer='+':'.join(a+b+'='+str(matrix[i][j]*q+((1-q) if i==j else 0)) for i,a in enumerate('rgb') for j,b in enumerate('rgb')))
 return out

def brightness_filter(value):
 """The layer's brightness, as CSS brightness() in the preview: every colour channel times the value."""
 value=float(value)
 if value==1:return []
 return ['lutrgb='+':'.join(channel+"='clip(val*"+str(value)+"\\,0\\,255)'" for channel in ('r','g','b'))]

SHARPNESS_STRENGTH = 3


def sharpness_filter(value):
    """The layer's sharpness (0..1), as Pillow's Sharpness at 1 + STRENGTH·value and the preview's SVG kernel: (1 − f)·smooth +
    f·picture with smooth the 3×3 kernel 1 1 1 / 1 5 1 / 1 1 1 over 13, in whole numbers over 1300 (user, 3 December 2026).
    STRENGTH is 3 since the same day («різкість не змінює нічого»: at 1 + value even 100% was hard to see)."""
    p=round(float(value)*100*SHARPNESS_STRENGTH)
    if p<=0:return []
    m=' '.join([f'-{p}']*4+[str(1300+8*p)]+[f'-{p}']*4)
    planes=':'.join(f"{i}m='{m}':{i}rdiv=1/1300" for i in range(3))
    return ['format=gbrap',f"convolution={planes}:3m='0 0 0 0 1 0 0 0 0':3rdiv=1",'format=rgba']

def contrast_filter(value):
 value=float(value)
 if value==1:return []
 luminance="(.2126*r(X,Y)+.7152*g(X,Y)+.0722*b(X,Y)-127.5)"
 delta=f"({value}-1)*{luminance}"
 return ["geq="+":".join(channel+"='clip("+channel+"(X,Y)+"+delta+",0,255)'" for channel in ('r','g','b'))+":a='alpha(X,Y)'"]
