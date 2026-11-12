-- يُنفَّذ اختيارياً في المرحلة 3 عند الحاجة لاستعلامات مكانية (ST_Intersects...).
-- الجداول تُنشأ حالياً عبر SQLAlchemy (create_all)؛ في المرحلة 3 انتقل إلى Alembic.
CREATE EXTENSION IF NOT EXISTS postgis;
