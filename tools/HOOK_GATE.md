# Hook gate — تركيب قبل الرفع (tare-bot · YouTube_Manger · KIDS_FACTORY)

الملف: `tools/hook_gate.py` (ffmpeg + numpy + Pillow). بيرجّع exit 1 = FAIL.
من غير tesseract عربي بيشتغل **warn-only** تلقائيًا: يسجل FAIL بأرقامه ومايمنعش الرفع.

## ١) الخطوة في الـworkflow (قبل خطوة الرفع مباشرة)

```yaml
- name: Hook gate (first second)
  run: |
    sudo apt-get update -qq && sudo apt-get install -y -qq tesseract-ocr tesseract-ocr-ara
    python -m pip install --quiet numpy pillow
    python tools/hook_gate.py "$VIDEO_PATH" --log hook_gate_log.jsonl
  # أول ما tesseract-ocr-ara يتسطّب، الـgate بيبقى حاجب تلقائيًا (exit 1 يوقف الخطوة)
  env:
    VIDEO_PATH: ${{ steps.render.outputs.video }}   # حط مسار الفيديو النهائي هنا

- name: Upload hook gate log
  if: always()
  uses: actions/upload-artifact@v4
  with:
    name: hook-gate-log
    path: hook_gate_log.jsonl
```

- `VIDEO_PATH` = نفس الملف اللي خطوة الرفع بتقراه.
- أول ما الـOCR العربي يتسطّب، أي FAIL بيوقف الرفع. قبل كده بيشتغل warn-only.
- كل FAIL بيتكتب سطر JSON فيه: السطوع · الحركة · ارتفاع شريط النص · عرضه · مكانه · سبب الفشل.

## ٢) البوابة (معايرة على شغلنا، ٩ ديسمبر ٢٠٢٦)

PASS لو واحد من الاتنين:
- **A) كارت نص مقروء:** أطول شريط نص ≥ ٢٫٥٪ من ارتفاع الفريم، ≥ ٣٠٪ من العرض، ≥ ٨ جليف، ويبدأ في التلت العلوي (≤ ٤٥٪)، ومؤكد بـOCR عربي.
- **B) ساطع ومتحرك:** متوسط السطوع ≥ ٣٠٪ + حركة ≥ ١٫٠ في نص الفريم (بين ٠ و٠٫٥ ثانية).

بيفشل كمان لو اللوجو > ٨٪ من الفريم أو في نصه (لما `--logo` يتحدد).

الأرقام دي معايرة على: مومياء فمها مفتوح (PASS · ٣٤٫٥٪ سطوع · ٢٫٦١٪×٣٤٫٦٪ نص)، موناليزا (PASS · ٣٫٧٪×٥٧٫٣٪)، أكبر مقبرة في منغوليا (FAIL · ١٠٫٨٪ · ٠٫١٨٪)، سجا/ستارة (FAIL · ٠٫١٢٪ نص)، فريم أول أسود (FAIL · ٠٪).
