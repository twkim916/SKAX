-- 그랑프리 리뷰에 쓰는 추월, 출발 순서, 챔피언십 순위.
create table f1.overtakes (
    session_key              integer not null references f1.sessions on delete cascade,
    date                     timestamptz not null,
    overtaking_driver_number smallint not null,
    overtaken_driver_number  smallint not null,
    position                 smallint,
    primary key (session_key, date, overtaking_driver_number, overtaken_driver_number)
);
comment on table f1.overtakes is '순위가 바뀐 기록. 피트스탑으로 바뀐 것도 섞여 있을 수 있다. position은 앞지른 뒤의 순위';

create table f1.starting_grid (
    session_key   integer not null references f1.sessions on delete cascade,
    driver_number smallint not null,
    position      smallint,
    lap_duration  double precision,
    primary key (session_key, driver_number)
);
comment on table f1.starting_grid is 'session_key는 결승이 아니라 출발 순서를 정한 퀄리파잉 세션';

create table f1.championship_drivers (
    session_key      integer not null references f1.sessions on delete cascade,
    driver_number    smallint not null,
    position_start   smallint,
    position_current smallint,
    points_start     double precision,
    points_current   double precision,
    primary key (session_key, driver_number)
);
comment on table f1.championship_drivers is '_start는 세션 전, _current는 세션 뒤의 값';

create table f1.championship_teams (
    session_key      integer not null references f1.sessions on delete cascade,
    team_name        text not null,
    position_start   smallint,
    position_current smallint,
    points_start     double precision,
    points_current   double precision,
    primary key (session_key, team_name)
);
comment on table f1.championship_teams is '_start는 세션 전, _current는 세션 뒤의 값';

revoke all on f1.overtakes, f1.starting_grid, f1.championship_drivers, f1.championship_teams
    from public, anon, authenticated;

alter table f1.overtakes            enable row level security;
alter table f1.starting_grid        enable row level security;
alter table f1.championship_drivers enable row level security;
alter table f1.championship_teams   enable row level security;
