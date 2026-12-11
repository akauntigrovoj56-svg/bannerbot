import asyncio, json, subprocess
FPS = 24
MAX_WIDTH = 1280
MAX_HEIGHT = 720
DEFAULT_IMAGE_SECONDS = 5.0

def probe(path: str) -> dict:
    raw = subprocess.run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',path], capture_output=True, text=True, check=True).stdout
    d = json.loads(raw)
    v = next(s for s in d['streams'] if s['codec_type']=='video')
    w,h = int(v['width']),int(v['height'])
    rot = int(v.get('tags',{}).get('rotate',0) or 0)
    for sd in v.get('side_data_list',[]):
        if 'rotation' in sd: rot = int(sd['rotation'])
    if abs(rot) in (90,270): w,h=h,w
    dur = float(d.get('format',{}).get('duration') or v.get('duration') or 0)
    return {'w':w,'h':h,'dur':dur,'audio':any(s['codec_type']=='audio' for s in d['streams'])}

def auto_duration(banner, is_image, voice=None):
    if voice:
        d = float(subprocess.run(['ffprobe','-v','error','-show_entries','format=duration','-of','default=noprint_wrappers=1:nokey=1',voice],capture_output=True,text=True,check=True).stdout.strip() or 0)
        if d > 0: return d
    if not is_image:
        d = probe(banner)['dur']
        if d > 0: return d
    return DEFAULT_IMAGE_SECONDS

def _build_cmd(main,banner,is_image,times,duration,out,voice=None):
    m=probe(main)
    # Cap processing at 720p to keep FFmpeg within Render Free's 512 MB RAM.
    scale=min(1.0, MAX_WIDTH/max(1,m['w']), MAX_HEIGHT/max(1,m['h']))
    W=max(2, int(m['w']*scale)//2*2); H=max(2, int(m['h']*scale)//2*2)
    times=sorted({round(float(t),2) for t in times if 0.1<float(t)<m['dur']-0.1})
    if not times: raise ValueError('Все тайм-коды должны находиться внутри длительности основного видео.')
    bd=max(0.5,min(float(duration),120.0)); n=len(times)
    inputs=['-i',main]
    if is_image: inputs += ['-loop','1','-t',str(bd),'-i',banner]
    else: inputs += ['-stream_loop','-1','-i',banner]
    voice_index=None
    if voice:
        voice_index=2; inputs += ['-stream_loop','-1','-i',voice]
    f=[]
    f.append(f'[0:v]fps={FPS},scale={W}:{H},setsar=1,format=yuv420p,split={2*n+1}' + ''.join(f'[m{i}]' for i in range(2*n+1)))
    bounds=[0.0]+times+[None]
    for i,(s,e) in enumerate(zip(bounds[:-1],bounds[1:])):
        en=f':end={e}' if e is not None else ''
        f.append(f'[m{i}]trim=start={s}{en},setpts=PTS-STARTPTS[pv{i}]')
    for i,t in enumerate(times):
        s=max(t-1/FPS,0)
        f.append(f'[m{n+1+i}]trim=start={s}:end={t},setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration={bd},trim=duration={bd},setpts=PTS-STARTPTS[fz{i}]')
    f.append(f'[1:v]fps={FPS},scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1,chromakey=0x00FF00:0.22:0.08,format=yuva420p,split={n}' + ''.join(f'[b{i}]' for i in range(n)))
    for i in range(n):
        f.append(f'[fz{i}][b{i}]overlay=(W-w)/2:(H-h)/2:eof_action=pass:format=auto,trim=duration={bd},setpts=PTS-STARTPTS,format=yuv420p[fv{i}]')
    # Main audio is segmented around every pause; the inserted segment gets voice/banner audio.
    if m['audio']:
        f.append(f'[0:a]asplit={n+1}' + ''.join(f'[ma{i}]' for i in range(n+1)))
        for i,(s,e) in enumerate(zip(bounds[:-1],bounds[1:])):
            en=f':end={e}' if e is not None else ''
            f.append(f'[ma{i}]atrim=start={s}{en},asetpts=PTS-STARTPTS,aresample=44100,aformat=channel_layouts=stereo[pa{i}]')
    else:
        for i,(s,e) in enumerate(zip(bounds[:-1],bounds[1:])):
            ln=(e if e is not None else m['dur'])-s
            f.append(f'anullsrc=r=44100:cl=stereo,atrim=duration={ln:.3f}[pa{i}]')
    audio_label=None
    if voice_index is not None: audio_label=f'{voice_index}:a'
    elif not is_image and probe(banner)['audio']: audio_label='1:a'
    if audio_label:
        f.append(f'[{audio_label}]asplit={n}' + ''.join(f'[srca{i}]' for i in range(n)))
        for i in range(n):
            f.append(f'[srca{i}]atrim=duration={bd},asetpts=PTS-STARTPTS,aresample=44100,aformat=channel_layouts=stereo[fa{i}]')
    else:
        for i in range(n):
            f.append(f'anullsrc=r=44100:cl=stereo,atrim=duration={bd},asetpts=PTS-STARTPTS[fa{i}]')
    seq=[]
    for i in range(n+1):
        seq.append(f'[pv{i}][pa{i}]')
        if i<n: seq.append(f'[fv{i}][fa{i}]')
    f.append(''.join(seq)+f'concat=n={2*n+1}:v=1:a=1[v][a]')
    return ['ffmpeg','-y','-threads','1','-filter_threads','1','-filter_complex_threads','1',*inputs,'-filter_complex',';'.join(f),'-map','[v]','-map','[a]','-c:v','libx264','-threads','1','-preset','ultrafast','-crf','26','-pix_fmt','yuv420p','-c:a','aac','-b:a','96k','-movflags','+faststart',out]

async def make_video(main,banner,is_image,times,duration,out,voice=None):
    cmd=await asyncio.to_thread(_build_cmd,main,banner,is_image,times,duration,out,voice)
    proc=await asyncio.create_subprocess_exec(*cmd,stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.PIPE)
    try:
        _,err=await asyncio.wait_for(proc.communicate(), timeout=900)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise RuntimeError('Обработка превысила 15 минут и была остановлена. Попробуй более короткое видео.')
    if proc.returncode: raise RuntimeError(err.decode(errors='ignore')[-1200:])
