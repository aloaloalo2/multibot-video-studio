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

# «Корекція» of a timeline layer, the same five sliders as a thumbnail's (user, 4 December 2026: «таку саму на таймлайн…
# щоб все було ідентично»): brightness as exposure in stops (±2 at ±100), shadows and highlights on their own end of the
# tones, contrast on the lightness alone, and sharpness as an unsharp mask (the picture plus three times, at 100, its
# difference from a blur of one pixel of the frame). frontend/universal.js layerToneFilter draws the same in the preview.
TONE_KEYS = ('brightness', 'shadows', 'highlights', 'contrast', 'saturation', 'sharpness')
TONE_SHARP_GAIN = 3
TONE_SHARP_SIGMA = 1.0


def tone_curve(brightness=0, shadows=0, highlights=0):
    """0..1 in, 0..1 out; backend/thumbnail_logo.tone_curve is the same curve."""
    gain = 2 ** (brightness / 50)
    s, h = shadows / 100, highlights / 100

    def curve(x):
        y = min(1.0, x * gain)
        y = min(1.0, max(0.0, y + s * 1.6 * y * (1 - y) ** 2))
        return min(1.0, max(0.0, y + h * 1.6 * y * y * (1 - y)))
    return curve


def sharpen_kernel(sharpness):
    """The 7×7 unsharp kernel in whole numbers over its divisor: (1 + a)·picture − a·gaussian(σ = 1), a = 3·value/100."""
    import math
    a = TONE_SHARP_GAIN * sharpness / 100
    g = [math.exp(-(i * i) / (2 * TONE_SHARP_SIGMA ** 2)) for i in range(-3, 4)]
    blur = [[x * y for x in g] for y in g]
    total = sum(map(sum, blur))
    scale = 4096
    weights = [[-a * v / total for v in row] for row in blur]
    weights[3][3] += 1 + a
    ints = [[round(v * scale) for v in row] for row in weights]
    ints[3][3] += scale - sum(map(sum, ints))   # the kernel keeps flat areas as they are
    return ints, scale


def tone_filters(tone):
    """FFmpeg filters for a layer's «Корекція» (`tone` holds TONE_KEYS, −100..100, sharpness 0..100)."""
    if not tone:
        return []
    b, s, h, c, sat, sharp = (float(tone.get(k, 0) or 0) for k in TONE_KEYS)
    out = []
    if b or s or h:
        # the curve itself, evaluated once for each of the 256 values (lutrgb builds a table), rounded to the nearest
        g, sh, hi = 2 ** (b / 50), s / 100, h / 100
        expr = (f"st(0\\,min(1\\,val/255*{g:.10f}));"
                f"st(0\\,min(1\\,max(0\\,ld(0)+{sh:.6f}*1.6*ld(0)*pow(1-ld(0)\\,2))));"
                f"floor(255*min(1\\,max(0\\,ld(0)+{hi:.6f}*1.6*ld(0)*ld(0)*(1-ld(0))))+0.5)")
        out.append('lutrgb=' + ':'.join(f"{ch}='{expr}'" for ch in 'rgb'))
    if c:
        k = c / 100
        luminance = '(.299*r(X,Y)+.587*g(X,Y)+.114*b(X,Y)-127.5)'
        out.append('geq=' + ':'.join(f"{ch}='clip({ch}(X,Y)+{k}*{luminance},0,255)'" for ch in 'rgb') + ":a='alpha(X,Y)'")
    if sat:
        # colour away from or towards its own grey (user, 4 December 2026: «насыщенность»)
        f, w = 1 + sat / 100, (.299, .587, .114)
        out.append('colorchannelmixer=' + ':'.join(f'{a}{b}={(1 - f) * w[j] + (f if i == j else 0):.6f}' for i, a in enumerate('rgb') for j, b in enumerate('rgb')))
    if sharp > 0:
        ints, scale = sharpen_kernel(sharp)
        m = ' '.join(str(v) for row in ints for v in row)
        planes = ':'.join(f"{i}m='{m}':{i}rdiv=1/{scale}" for i in range(3))
        out += ['format=gbrap', f"convolution={planes}:3m='0 0 0 0 1 0 0 0 0':3rdiv=1", 'format=rgba']
    return out
