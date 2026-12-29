create unique index if not exists invoice_cycle on records(tenant_id,(data->>'month')) where kind='invoices';
create unique index if not exists payment_link on records((data->>'link')) where kind='invoices' and data->>'link' is not null;
create index if not exists by_time on records(tenant_id,kind,created_at);
create index if not exists session_token on records(tenant_id,(data->>'hash')) where kind='sessions';
