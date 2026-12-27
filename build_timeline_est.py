#!/usr/bin/env python3
"""Line-keyed shot plan from a sealed script, before any audio exists.

  python3 build_timeline_est.py saja7_script_draft.md saja7_timeline_est.csv --total 552

Groups spoken lines into 4.0-5.5 s shots by estimated word timing (total_seconds is
distributed by word count), tags each shot with a visual category from keywords, and
writes shot_no / est_t_in / est_t_out / est_dur / lines / n_lines / category / shot_key.
Timings are ESTIMATES until the master audio lands; re-cut from the real timeline then.
"""
import argparse,csv,re,sys
KW={
 'سجن':['قضبان','زنزانة','الزنزانة','سجن','السجن','حبس','الحبس','محبوس','قفص','زنازين','الأسوار','اسوار'],
 'محكمة':['محكمة','المحكمة','قاضى','القاضى','القاضي','محاكمة','المحاكمة','جلسة','الجلسة','محامى','المحامى','هيئة','النقض','استئناف','حكم','الحكم','المتهم','قضية','القضية'],
 'ورق':['ورق','الورق','ورقة','أوراق','اوراق','ملف','الملف','ملفات','اعتراف','الاعتراف','اعترف','كتاب','الكتاب','كتب','مكتوب','اتكتب','انكتب','سجل','السجل','تقرير','شهادة','محضر','توقيع','جواب','رسالة','صور','الصورة','صورة'],
 'باب':['باب','الباب','أبواب','ابواب','بوابة','قفل','القفل','مفتاح','المفتاح','مفتاحه'],
 'ايد':['إيد','ايد','إيده','ايده','إيديهم','صوابع','أصابع','اصابع','كف','كفه'],
 'ام':['أم','الأم','أمه','امه','ابن','ابنه','عيال','ولاد','أولاد','طفل','الطفل','بنت','اخته','أخوه'],
 'بيت':['بيت','البيت','أوضة','اوضة','غرفة','الغرفة','حجرة','دار','الدار','بيتهم','الطاولة','طاولة'],
 'شارع':['شارع','الشارع','حارة','الحارة','حوارى','زقاق','طريق','الطريق','ميدان','شوارع'],
 'ليل':['ليل','الليل','بالليل','ظلمة','الضلمة','ضلمة','عتمة','فجر','الفجر','مغرب','لمبة','اللمبة'],
 'مطر':['مطر','المطر','شتا','الشتا','بردان'],
 'طين':['طين','الطين','أرض','ارض','تراب','حفر','حفرة','الحفرة'],
 'دين':['جامع','الجامع','مسجد','المسجد','قنطرة','مأذنة','مئذنة','عمارة'],
 'دخان':['دخان','الدخان','سيجارة','سجارة'],
 'شمع':['شمع','شمعة','الشمعة'],
 'سلم':['سلم','السلم','سلالم','درج','الدرج','طابق'],
}
def cat_of(t):
    best=None;bn=0
    for c,ws in KW.items():
        n=sum(t.count(w) for w in ws)
        if n>bn: bn=n;best=c
    return best
def main():
    ap=argparse.ArgumentParser();ap.add_argument('script');ap.add_argument('out')
    ap.add_argument('--total',type=float,required=True,help='estimated master duration in seconds')
    ap.add_argument('--max-shot',type=float,default=5.5,help='hard cap per shot (Wan clip = 121/24 = 5.0417 s)')
    n=ap.parse_args()
    src=open('/downloads/'+n.script,encoding='utf-8').read().split('\n')
    lines=[l.strip() for l in src if l.strip() and not l.startswith('#') and not l.startswith('---')
           and not re.match(r'^(topic|dialect|dialect_reference):',l.strip())]
    words=[len(l.split()) for l in lines]; W=sum(words)
    est=[n.total*w/W for w in words]
    starts=[]; t=0.0
    for e in est: starts.append(t); t+=e
    ends=[s+e for s,e in zip(starts,est)]
    shots=[];cur=[]
    for i in range(len(lines)):
        if cur and ends[i]-starts[cur[0]]>n.max_shot:
            shots.append(cur);cur=[i]
        else:
            cur.append(i)
    if cur: shots.append(cur)
    split=[]
    for g in shots:
        d=ends[g[-1]]-starts[g[0]]
        if d>n.max_shot and len(g)==1:
            split.append(g);split.append(g)
        else:
            split.append(g)
    shots=split
    if cur:
        if shots: shots[-1]=shots[-1]+cur
        else: shots.append(cur)
    rows=[]
    for k,g in enumerate(shots,1):
        tin=starts[g[0]]; tout=starts[g[-1]+1] if g[-1]+1<len(lines) else n.total
        cat=None
        for i in g:
            c=cat_of(lines[i])
            if c: cat=c;break
        rows.append({'shot_no':k,'est_t_in':round(tin,2),'est_t_out':round(tout,2),'est_dur':round(tout-tin,2),
                     'lines':f"L{g[0]+1:03d}..L{g[-1]+1:03d}",'n_lines':len(g),
                     'category':cat or 'عام','shot_key':f"S{k:03d}",'line_text':lines[g[0]]})
    with open('/downloads/'+n.out,'w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0].keys()));w.writeheader();w.writerows(rows)
    from collections import Counter
    print(f"{n.out}: lines={len(lines)} words={W} est_total={n.total}s shots={len(rows)}")
    print('cats',dict(Counter(r['category'] for r in rows)))
    print('dur range',min(r['est_dur'] for r in rows),max(r['est_dur'] for r in rows))
if __name__=='__main__': main()
