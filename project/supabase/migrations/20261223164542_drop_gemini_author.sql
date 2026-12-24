-- 요약은 Claude Code나 사람이 쓴다. Gemini는 쓰지 않는다.
alter table f1.race_summaries drop constraint race_summaries_author_check;
alter table f1.race_summaries add constraint race_summaries_author_check check (author in ('claude', 'person'));
comment on table f1.race_summaries is '화면에 보여줄 요약. author는 누가 썼는지다(claude, person)';
