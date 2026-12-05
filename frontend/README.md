# Sentinel X — Command Center (Next.js)

See the root [README](../README.md) for the full setup.

```bash
cp .env.example .env.local     # NEXT_PUBLIC_API_URL=http://localhost:8000
npm install
npm run dev                    # http://localhost:3000
```

- `lib/api.ts`: the single, centralized API client. Every backend call goes through it.
- `lib/types.ts`: response types mirroring the FastAPI serializers.
- `components/incident.tsx`: diagnosis, evidence, recovery and verification panels, shared by three pages.
- Next 16 with Cache Components: URL/params hooks live inside `<Suspense>` (see `components/Shell.tsx`).
