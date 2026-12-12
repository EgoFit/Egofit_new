# Coach resume storage

Coach application PDFs use `PrivateCoachResumeStorage`. Its default filesystem
location is outside `MEDIA_ROOT`; deployments can set
`COACH_RESUME_PRIVATE_MEDIA_ROOT` to a persistent private directory. An
S3-compatible private bucket is also supported with
`COACH_RESUME_PRIVATE_STORAGE_BACKEND=s3` and the
`COACH_RESUME_PRIVATE_S3_*` settings in `.env.example`.

After deploying the model migration and configuring private storage, inspect
existing application PDFs with:

```text
python manage.py migrate_coach_resumes_to_private --dry-run
```

Then run the same command without `--dry-run`. It copies and verifies every
legacy PDF, updates its database reference, and asks the existing public media
storage to remove the old copy. Public application media routes reject both
legacy and new resume paths. If a legacy object is shared by another media
record, the public storage's reference check keeps that object in place for
manual review.

The administration portal and `/Mpannel/` download resumes through
authenticated, no-store responses. The public coach directory never exposes
application PDFs, account phone numbers, or account email addresses.
