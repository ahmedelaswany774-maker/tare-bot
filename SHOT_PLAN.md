# خطة اللقطات — إعادة البناء بأمر واحد

كل ملفات اللقطات (CSV + provenance) بتتولّد من **السكريبت المختوم** بأدوات فى الريبو. مفيش ملف بيتكتب بالإيد.

## الأدوات
| الملف | بيعمل إيه |
|---|---|
| `build_timeline_est.py` | بيقسّم السطور لمشاهد، وبيحسب التوقيت من عدد الكلمات، وبيوسم كل مشهد بفئة بصرية |
| `build_prompts.py` | بيضيف `prompt_en` لكل مشهد + يرقّم الدفعات (١٠ لكل دفعة) |
| `resplit_for_clips.py` | بيقسّم أى مشهد أطول من الكليب الواحد |
| `repeat_scan.py` | بيكشف تكرار السِت فى الماستر (فرق بكسل، مش كورِليشن) |

## إعادة بناء «القاتل اعترف» (١٢٧ كليب · ٤٤٠٫١١ ث)
```bash
python3 build_prompts.py ep1_timeline.csv                      # 92 مشهد + برومبت
python3 - <<'EOF'                                              # تقسيم اللى أطول من 5.0417 ث
# (السكربت المضمّن فى resplit_for_clips.py بيشتغل على أعمدة est_*؛
#  ep1 بيستخدم t_in/t_out_full — شوف الأمر اللى تحت)
EOF
```
**المصدر الأساسى لـep1** هو `timeline-7866d7d4.json` (توقيتات الصوت الحقيقية من ES-049) + `qisas_original_tafa_ep1.md` (md5 `289146c9`).

## إعادة بناء ج٦ (١٩١ كليب · ٦٤٧ ث تقديرى)
```bash
python3 build_timeline_est.py saja6_script_draft.md saja6_plan.csv --total 647 --max-shot 5.0417
python3 build_prompts.py saja6_plan.csv
# ثم قصّ أى مشهد > 5.0417 ث (نفس منطق resplit)
```

## إعادة بناء ج٧ (١٥٠ كليب · ٥٥٢ ث تقديرى)
```bash
python3 build_timeline_est.py saja7_script_draft.md saja7_plan.csv --total 552 --max-shot 5.0417
python3 build_prompts.py saja7_plan.csv
```

## القاعدة
**الكليب الواحد = ١٢١ فريم @٢٤fps = ٥٫٠٤١٧ ث** (سقف الموديل). أى مشهد أطول بيتقسم، **وممنوع القطع جوه السطر** — التزامن مع الصوت أغلى من وقت GPU.
