-- Claude Code가 계산 결과를 읽고 쓴 요약도 작성자를 구분해 저장한다.
alter table f1.race_summaries drop constraint race_summaries_author_check;
alter table f1.race_summaries add constraint race_summaries_author_check check (author in ('gemini', 'claude', 'person'));
comment on table f1.race_summaries is '화면에 보여줄 요약. author는 누가 썼는지다(gemini, claude, person)';
