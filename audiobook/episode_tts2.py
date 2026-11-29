"""DRY RUN ONLY. Voices a full episode with the channel Fish voice, checks every piece with ASR
(names + age must be read literally), re-generates only the failing piece (max 4 attempts),
writes audiobook/episode_dry/<slug>/. Never uploads anywhere, no YouTube secrets used."""
import json,os,re,sys,time,requests,subprocess
slug=sys.argv[1];src=sys.argv[2]
out=f'audiobook/episode_dry/{slug}';os.makedirs(out,exist_ok=True)
L=[l.strip() for l in open(src,encoding='utf-8').read().split('\n') if l.strip()]
txt=' '.join(l for l in L if not l.startswith('الفصل '))
pieces=[];cur=''
for s in re.split(r'(?<=[.!؟?…])\s+',txt):
    if cur and len(cur)+len(s)>600: pieces.append(cur);cur=s
    else: cur=(cur+' '+s).strip()
if cur: pieces.append(cur)
print('pieces',len(pieces),'chars',sum(map(len,pieces)),flush=True)
def norm(s):
    s=re.sub('[\u064b-\u0652\u0640]','',s);s=re.sub('[إأآ]','ا',s);s=s.replace('ى','ي').replace('ة','ه').replace('گ','ك').replace('چ','ج')
    return re.sub(r'[^\w\s]',' ',s)
NAMES=[('zainab','زينب',['زينب']),('majid','ماجد',['ماجد']),('hasan','حسن',['حسن']),('karim','كريم',['كريم']),
 ('um_subhi','ام صبحي',['ام صبحي','ام صبحى','امصبحي']),('mashhuf','مشحوف',['مشحوف','مشهوف']),('mardi','مردي',['مردي','مردى']),
 ('salih','صالح',['صالح']),('jasim','جاسم',['جاسم']),('age20','عشرين',['عشرين','20'])]
def need(p):
    n=norm(p);r=[]
    for k,w,alts in NAMES:
        c=n.count(w)
        if c: r.append((k,-(-c*3//4),alts))
    return r
def missing(p,asr):
    a=norm(asr);m=[]
    for k,c,alts in need(p):
        got=sum(a.count(x) for x in alts)
        if got<c: m.append(f'{k}:{got}/{c}')
    return m
subprocess.run([sys.executable,'-m','pip','install','-q','--only-binary=av','av==13.1.0'],check=True)
from faster_whisper import WhisperModel
W=WhisperModel('small',device='cpu',compute_type='int8')
def asr(f):
    segs,_=W.transcribe(f,language='ar',beam_size=5);return ' '.join(s.text for s in segs)
H={'Authorization':'Bearer '+os.environ['FISH_API_KEY']}
try: print('credit',requests.get('https://api.fish.audio/wallet/self/api-credit',headers=H,timeout=30).text[:200])
except Exception as e: print('credit check failed',str(e)[:80])
def tts(p):
    for k in range(5):
        r=requests.post('https://api.fish.audio/v1/tts',headers={**H,'Content-Type':'application/json','model':'s2.1-pro-free'},json={'text':p,'reference_id':os.environ['FISH_VOICE_ID'],'format':'mp3'},timeout=240)
        if r.status_code==200: return r.content
        print('tts http',r.status_code,r.text[:150],flush=True)
        if r.status_code in (401,402,403): raise SystemExit('fish refused: '+str(r.status_code))
        time.sleep(15*(k+1))
    raise SystemExit('tts failed')
report=[];files=[]
for i,p in enumerate(pieces):
    best=None;attempts=[]
    for a in range(1,5):
        f=f'{out}/p{i:02d}.mp3';open(f,'wb').write(tts(p))
        t=asr(f);m=missing(p,t);attempts.append({'attempt':a,'missing':m,'asr_head':t[:80]})
        print(i,a,m,flush=True)
        if not m: break
    report.append({'piece':i,'chars':len(p),'need':[x[0] for x in need(p)],'attempts':attempts,'final_ok':not m,'final_missing':m,'text_head':p[:60]})
    files.append(f)
    json.dump(report,open(f'{out}/report.json','w'),ensure_ascii=False,indent=1)
open('/tmp/fl.txt','w').write(''.join(f"file '{os.path.abspath(f)}'\n" for f in files))
subprocess.run(['ffmpeg','-y','-loglevel','error','-f','concat','-safe','0','-i','/tmp/fl.txt','-c','copy',f'{out}/episode.mp3'],check=True)
print('duration',subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',f'{out}/episode.mp3']).decode())
bad=[r['piece'] for r in report if not r['final_ok']]
print('pieces still failing after 4 attempts:',bad)
