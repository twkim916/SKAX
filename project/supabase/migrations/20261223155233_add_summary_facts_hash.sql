-- 요약을 만들 때 쓴 자료의 지문. 지금 계산한 자료와 다르면 오래된 요약이다.
alter table f1.race_summaries add column facts_hash text not null;
