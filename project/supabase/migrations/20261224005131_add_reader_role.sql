-- 웹 화면이 쓰는 읽기 전용 계정. 비밀번호가 없어 이 상태로는 로그인할 수 없다.
-- 비밀번호는 Supabase SQL Editor에서 직접 정하고, 저장소에는 적지 않는다.
create role pitstop_reader with login noinherit connection limit 10;
-- 아래 두 설정은 실수를 막는 용도다. 로그인한 계정이 스스로 바꿀 수 있어, 수정은 select만 준 권한으로 막는다.
alter role pitstop_reader set default_transaction_read_only = on;
alter role pitstop_reader set statement_timeout = '30s';
-- 테스트에서 이 계정의 권한을 확인할 수 있게 한다.
grant pitstop_reader to postgres;

grant usage on schema f1 to pitstop_reader;

-- 화면에서 읽는 테이블만 연다. ingest_log와 intervals는 화면에서 쓰지 않는다.
do $$
declare
    name text;
begin
    foreach name in array array[
        'meetings', 'sessions', 'drivers', 'laps', 'stints', 'pit_stops', 'positions',
        'race_control', 'weather', 'session_results', 'overtakes', 'starting_grid',
        'championship_drivers', 'championship_teams', 'race_summaries'
    ]
    loop
        execute format('grant select on f1.%I to pitstop_reader', name);
        execute format('create policy reader_select on f1.%I for select to pitstop_reader using (true)', name);
    end loop;
end
$$;
