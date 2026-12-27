#!/usr/bin/env python3
"""Add a generation prompt to every shot row of a timeline plan.

  python3 build_prompts.py saja6_timeline_plan.csv
Writes <name>_prompts.csv with prompt_en + batch (10 shots per batch, time order).
Prompts follow the channel's visual law: no faces, no legible text, no Western
decor, always a motion clause (the motion gate needs >=3% moving pixels).
"""
import csv,sys,re
STYLE="Iraqi drama, photoreal live-action, dusty 1990s Iraq, 35mm film look"
SETTING={
 'سجن':"a prison cell, thick iron bars, one shaft of daylight",
 'محكمة':"an Iraqi courtroom, worn wooden bench, stacked case files",
 'ورق':"a wooden table with loose documents and a bare hanging bulb",
 'باب':"an old painted wooden door with an iron latch",
 'ايد':"a close-up of a weathered hand on a wooden surface",
 'ام':"a quiet room with an empty chair, a window and a folded shawl",
 'بيت':"an old Iraqi house interior, cracked plaster walls, low light",
 'شارع':"a narrow Iraqi street at dusk, mud-brick walls",
 'ليل':"a dark room at night, one weak light source",
 'مطر':"rain running down a dirty window pane",
 'طين':"bare packed earth, dust hanging in the air",
 'دين':"an old mosque courtyard, stone arches",
 'دخان':"smoke curling in a dark room",
 'شمع':"a single candle flame on a table",
 'سلم':"a worn stone staircase in a dark stairwell",
 'عام':"an old Iraqi interior, dust drifting in a shaft of light",
}
SUBJ=[
 ('صورة','a faded photograph lying on the table'),('لمبة','a bare bulb swinging above the table'),
 ('ورق','sheets of paper, a pen and an ink bottle'),('ملف','a thick case file tied with string'),
 ('اعتراف','a written confession page, pen resting on it'),('كتاب','a worn book open on the table'),
 ('قضبان','iron bars with light coming through'),('زنزانة','a cell door standing ajar'),
 ('محكمة','a judge bench seen from a low angle'),('قاضى','an empty judge chair behind a bench'),
 ('باب','a door half open, light spilling through'),('قفل','a padlock and chain hanging on a door'),
 ('مفتاح','a single key on a wooden table'),('إيد','a hand resting on a page'),
 ('صوابع','fingers tracing a line of writing'),('أم','a woman silhouette behind a window screen'),
 ('عيال','a child toy left on the floor'),('شباك','a window with a wooden screen, light behind it'),
 ('بيت','a room corner with a mattress and a metal trunk'),('شارع','a street seen through a doorway'),
 ('مطر','rain hitting the ground outside a doorway'),('شمع','a candle burning down'),
 ('دخان','cigarette smoke rising in a dark room'),('سلم','stairs going up into shadow'),
 ('جامع','a minaret against a pale sky'),('طين','cracked earth under a low sun'),
]
def subject(line):
    for k,v in SUBJ:
        if k in line: return v
    return None
def prompt(line,cat):
    s=subject(line) or "the empty room holding the scene"
    return (f"{STYLE}. {SETTING.get(cat,SETTING['عام'])}: {s}. "
            f"Slow camera push-in, dust drifting through the light, faint flicker. "
            f"No faces visible, no legible text, no logos, no Western decor, no subtitles.")
def main(path):
    rows=list(csv.DictReader(open(path)))
    for i,r in enumerate(rows):
        r['prompt_en']=prompt(r['line_text'],r['category'])
        r['batch']=str(i//10+1)
    out=path.replace('.csv','_prompts.csv')
    with open(out,'w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0].keys()));w.writeheader();w.writerows(rows)
    print(out,len(rows),"shots,",max(int(r['batch']) for r in rows),"batches")
    print("sample:",rows[0]['prompt_en'])
if __name__=='__main__': main(sys.argv[1])
