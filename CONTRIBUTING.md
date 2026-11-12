
1. **لا أحد يدفع مباشرة إلى `main`.** كل عمل في فرع، ثم Pull Request.
2. **الفرع:** `النوع/المسار-وصف-قصير` مثل `feat/data-sentinel-live-test` أو `fix/backend-geometry-422`.
   الأنواع: `feat` · `fix` · `docs` · `test` · `chore`. المسارات: `data` · `backend` · `agronomy` · `ml` · `frontend` · `iot`.
3. **الرسائل (commits):** `feat: ...` / `fix: ...` / `docs: ...` بالإنجليزية أو العربية، جملة واضحة.
4. **حجم الطلب:** يفضَّل أقل من 400 سطر. طلبات صغيرة متكررة أفضل من طلب ضخم.
5. **الدمج:** بعد نجاح CI + موافقة مراجع واحد (اثنين إن لمس `app/models.py` أو `app/services/explainer.py`). الدمج بنمط **Squash**.
6. **لكل ميزة اختبار.** أي تغيير في `app/services/` بلا اختبار يُرفض.

```powershell
python -m pip install -r requirements/dev.txt
python -m ruff check .
python scripts/check_repo.py
python -m pytest -q
```
الثلاثة يجب أن تنجح (CI يشغّلها نفسها).

| العقد | أين | القاعدة |
|---|---|---|
| شكل التوصية | `app/services/explainer.py` | **لا تحذف حقلاً ولا تغيّر اسمه** (الواجهة تعتمد عليه). الإضافة مسموحة. لا توصية بلا `reason` و`sources` و`limitations`. |
| الجداول | `app/models.py` | يغيّرها مسار الـ Backend فقط عبر هجرة (Alembic) بعد نقاش في issue. |
| الكتالوج الزراعي | `data/**/*.yaml` | يتحقق `catalog.py` من صيغته. كل رقم جديد يذكر مصدره في وصف الـ PR. |
| الأنابيب | `pipeline/` | تكتب فقط في `weather_daily` و`sat_observations` مع `source` صحيح، وبـ upsert. |
| الواجهة | `frontend/` | تتحدث مع الخلفية عبر HTTP فقط؛ لا تستورد من `app/`. |

قواعد البيانات (`*.db`)، ملف `.env`، نماذج مدرَّبة (`*.joblib`)، بيانات مزارعين أو إحداثيات حقول حقيقية، أي مفتاح أو كلمة مرور.
**بيانات المزارعين الحقيقية لا تدخل المستودع أبداً** (حدود الأراضي حساسة).
يفحص `scripts/check_repo.py` ذلك آلياً، لكن الفحص لا يعوّض الانتباه.

افتح Issue بقالب «خطأ» وأرفق الأمر ونص الخطأ كاملاً.
