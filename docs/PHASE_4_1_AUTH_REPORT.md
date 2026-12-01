# TechRoom — Phase 4.1 Auth, Comment Deletion & Reporting Report

## 1. Logout Token Revocation ([token_revocation.py](file:///c:/Users/tanis/Projects/TechRoom/backend/app/core/token_revocation.py), [security.py](file:///c:/Users/tanis/Projects/TechRoom/backend/app/core/security.py), [auth.py](file:///c:/Users/tanis/Projects/TechRoom/backend/app/api/v1/auth.py), [deps.py](file:///c:/Users/tanis/Projects/TechRoom/backend/app/api/deps.py))
- Added unique `jti` claims to both access and refresh JWTs.
- Implemented `POST /api/v1/auth/logout` to revoke both active access and refresh `jti`s in Redis (`revoked_jti:{jti}` with remaining TTL).
- Enforced single-use refresh token rotation in `POST /api/v1/auth/refresh`.
- `get_current_user` and `get_optional_current_user` reject revoked `jti`s; production mode fails closed (`503` on logout / `True` on `is_jti_revoked`) if Redis is unavailable.

## 2. Comment Deletion & Video Reporting ([social.py](file:///c:/Users/tanis/Projects/TechRoom/backend/app/models/social.py), [videos.py](file:///c:/Users/tanis/Projects/TechRoom/backend/app/api/v1/videos.py), [0003_phase4_1_social_and_ai_jobs.py](file:///c:/Users/tanis/Projects/TechRoom/backend/alembic/versions/0003_phase4_1_social_and_ai_jobs.py))
- Added `Comment.is_deleted` and `DELETE /api/v1/comments/{comment_id}` (author or `admin` only -> `403` IDOR protection, `404` when missing/deleted; excluded from `GET /videos/{id}/comments`).
- Added `VideoReport` (`uq_video_reporter_report`) and rate-limited `POST /api/v1/videos/{video_id}/report` (`401` unauthenticated, `422` invalid reason, `409` duplicate spam report, `201` created).
- All verified in `test_phase4_1_logout_revocation_and_fail_closed` and `test_phase4_1_comment_deletion_and_video_reporting`.
