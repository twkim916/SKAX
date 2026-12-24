-- OpenF1에서 수집한 2026 시즌 데이터.
-- 외부 공개 API(Data API)에 노출되지 않도록 public이 아닌 f1 스키마를 쓴다.
create schema f1;

create table f1.meetings (
    meeting_key        integer primary key,
    year               smallint not null,
    meeting_name       text not null,
    location           text not null,
    country_name       text not null,
    circuit_key        integer not null,
    circuit_short_name text not null,
    circuit_type       text,
    gmt_offset         text,
    date_start         timestamptz not null,
    date_end           timestamptz not null,
    is_cancelled       boolean not null default false
);

create table f1.sessions (
    session_key  integer primary key,
    meeting_key  integer not null references f1.meetings on delete cascade,
    session_type text not null,
    session_name text not null,
    date_start   timestamptz not null,
    date_end     timestamptz not null,
    is_cancelled boolean not null default false
);
comment on column f1.sessions.session_type is 'Practice, Qualifying, Race. 스프린트도 Race이므로 결승은 session_name = ''Race''로 고른다.';
create index sessions_meeting_key_idx on f1.sessions (meeting_key);

create table f1.drivers (
    session_key    integer not null references f1.sessions on delete cascade,
    driver_number  smallint not null,
    name_acronym   text,
    full_name      text,
    broadcast_name text,
    team_name      text,
    team_colour    text,
    primary key (session_key, driver_number)
);

create table f1.laps (
    session_key       integer not null references f1.sessions on delete cascade,
    driver_number     smallint not null,
    lap_number        smallint not null,
    date_start        timestamptz,
    lap_duration      double precision,
    duration_sector_1 double precision,
    duration_sector_2 double precision,
    duration_sector_3 double precision,
    i1_speed          smallint,
    i2_speed          smallint,
    st_speed          smallint,
    is_pit_out_lap    boolean not null default false,
    primary key (session_key, driver_number, lap_number)
);
comment on column f1.laps.lap_duration is '초. 기록이 없으면 null';

create table f1.stints (
    session_key       integer not null references f1.sessions on delete cascade,
    driver_number     smallint not null,
    stint_number      smallint not null,
    lap_start         smallint,
    lap_end           smallint,
    compound          text,
    tyre_age_at_start smallint,
    primary key (session_key, driver_number, stint_number)
);

create table f1.pit_stops (
    session_key   integer not null references f1.sessions on delete cascade,
    driver_number smallint not null,
    lap_number    smallint not null,
    date          timestamptz,
    lane_duration double precision,
    stop_duration double precision,
    primary key (session_key, driver_number, lap_number)
);
comment on column f1.pit_stops.lane_duration is '피트레인 통과 시간(초)';
comment on column f1.pit_stops.stop_duration is '정차 시간(초)';

create table f1.positions (
    session_key   integer not null references f1.sessions on delete cascade,
    driver_number smallint not null,
    date          timestamptz not null,
    position      smallint not null,
    primary key (session_key, driver_number, date)
);

create table f1.intervals (
    session_key            integer not null references f1.sessions on delete cascade,
    driver_number          smallint not null,
    date                   timestamptz not null,
    interval_s             double precision,
    interval_laps          smallint,
    gap_to_leader_s        double precision,
    gap_to_leader_laps     smallint,
    primary key (session_key, driver_number, date)
);
comment on table f1.intervals is '결승만 저장. OpenF1의 "+1 LAP" 같은 값은 *_laps 열에 숫자로 넣는다.';

create table f1.race_control (
    session_key      integer not null references f1.sessions on delete cascade,
    seq              integer not null,
    date             timestamptz not null,
    driver_number    smallint,
    lap_number       smallint,
    category         text,
    flag             text,
    scope            text,
    sector           smallint,
    qualifying_phase smallint,
    message          text,
    primary key (session_key, seq)
);
comment on column f1.race_control.seq is 'OpenF1 응답 순서';

create table f1.weather (
    session_key       integer not null references f1.sessions on delete cascade,
    date              timestamptz not null,
    air_temperature   double precision,
    track_temperature double precision,
    humidity          double precision,
    pressure          double precision,
    rainfall          double precision,
    wind_speed        double precision,
    wind_direction    smallint,
    primary key (session_key, date)
);

create table f1.session_results (
    session_key        integer not null references f1.sessions on delete cascade,
    driver_number      smallint not null,
    position           smallint,
    number_of_laps     smallint,
    points             double precision,
    dnf                boolean not null default false,
    dns                boolean not null default false,
    dsq                boolean not null default false,
    durations_s        double precision[],
    gap_to_leader_s    double precision,
    gap_to_leader_laps smallint,
    primary key (session_key, driver_number)
);
comment on column f1.session_results.durations_s is '결승은 총 시간 1개, 퀄리파잉은 Q1·Q2·Q3 기록';

create table f1.ingest_log (
    session_key integer not null references f1.sessions on delete cascade,
    endpoint    text not null,
    row_count   integer not null check (row_count >= 0),
    note        text,
    fetched_at  timestamptz not null default now(),
    primary key (session_key, endpoint)
);
comment on table f1.ingest_log is '세션·엔드포인트별 수집 결과. row_count = 0이면 결측';

-- 스키마를 실수로 노출해도 읽히지 않도록 권한과 행 보안을 함께 막는다.
revoke all on schema f1 from public, anon, authenticated;
revoke all on all tables in schema f1 from public, anon, authenticated;

alter table f1.meetings        enable row level security;
alter table f1.sessions        enable row level security;
alter table f1.drivers         enable row level security;
alter table f1.laps            enable row level security;
alter table f1.stints          enable row level security;
alter table f1.pit_stops       enable row level security;
alter table f1.positions       enable row level security;
alter table f1.intervals       enable row level security;
alter table f1.race_control    enable row level security;
alter table f1.weather         enable row level security;
alter table f1.session_results enable row level security;
alter table f1.ingest_log      enable row level security;
