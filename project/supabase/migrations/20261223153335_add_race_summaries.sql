-- 레이스마다 미리 만들어 둔 핵심 요약 세 줄.
create table f1.race_summaries (
    session_key integer primary key references f1.sessions on delete cascade,
    lines       text[] not null check (cardinality(lines) = 3),
    author      text not null check (author in ('gemini', 'person')),
    created_at  timestamptz not null default now()
);
comment on table f1.race_summaries is '화면에 보여줄 요약. author는 AI가 썼는지 사람이 썼는지다';

revoke all on f1.race_summaries from public, anon, authenticated;

alter table f1.race_summaries enable row level security;
