create table if not exists records(
tenant_id uuid not null,id uuid not null,kind text not null,data jsonb not null,
created_at timestamptz default now(),updated_at timestamptz default now(),
primary key(tenant_id,id));
create index if not exists lookup on records(tenant_id,kind);
create unique index if not exists phones on records(tenant_id,kind,(data->>'hash')) where kind in ('users','farmers');
create unique index if not exists admission on records(tenant_id,(data->>'meeting'),(data->>'farmer')) where kind='attendees';
create unique index if not exists provider_id on records((data->>'provider_id')) where kind='calls';
alter table records enable row level security;
alter table records force row level security;
drop policy if exists isolation on records;
create policy isolation on records using(tenant_id::text=current_setting('app.tenant',true));
