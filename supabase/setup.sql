-- =====================================================================
-- 悠悠有品 CS2 价格监测 · Supabase 免费多用户自选监控建表脚本
-- 使用方式：在 Supabase 控制台左侧打开「SQL Editor」->「New query」
--           整段粘贴本文件全部内容 -> 点击右下角绿色「Run」按钮即可！
-- =====================================================================

-- 1. 用户个人自选监控表（每个账号独立隔离，仅本人可读写）
create table if not exists public.user_watchlists (
  id bigint generated always as identity primary key,
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  csqaq_id text not null,
  skin_name text not null,
  wear text not null default '',
  category text not null default '',
  stattrak text not null default 'normal',
  cost numeric not null default 0,
  buy_alert numeric not null default 0,
  sell_alert numeric not null default 0,
  user_email text not null default '',
  last_alert_target numeric not null default 0,
  last_alert_sent_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, csqaq_id)
);

-- 兼容已建旧表：增量补充邮箱提醒字段（重复执行完全安全）
alter table public.user_watchlists add column if not exists user_email text not null default '';
alter table public.user_watchlists add column if not exists last_alert_target numeric not null default 0;
alter table public.user_watchlists add column if not exists last_alert_sent_at timestamptz;

create index if not exists idx_user_watchlists_user on public.user_watchlists (user_id);
create index if not exists idx_user_watchlists_csqaq on public.user_watchlists (csqaq_id);

alter table public.user_watchlists enable row level security;

drop policy if exists "Users can view own watchlist" on public.user_watchlists;
create policy "Users can view own watchlist"
  on public.user_watchlists for select
  using (auth.uid() = user_id);

drop policy if exists "Users can insert own watchlist" on public.user_watchlists;
create policy "Users can insert own watchlist"
  on public.user_watchlists for insert
  with check (auth.uid() = user_id);

drop policy if exists "Users can update own watchlist" on public.user_watchlists;
create policy "Users can update own watchlist"
  on public.user_watchlists for update
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

drop policy if exists "Users can delete own watchlist" on public.user_watchlists;
create policy "Users can delete own watchlist"
  on public.user_watchlists for delete
  using (auth.uid() = user_id);

-- 2. 云端自选实时行情表（由 GitHub Actions 每 2 小时自动刷新所有用户关注的不在 Top 50 里的饰品价格）
create table if not exists public.watched_prices (
  csqaq_id text primary key,
  item_json jsonb not null,
  updated_at timestamptz not null default now()
);

alter table public.watched_prices enable row level security;

drop policy if exists "Anyone can read watched prices" on public.watched_prices;
create policy "Anyone can read watched prices"
  on public.watched_prices for select
  using (true);

-- 3. 显式授权（新版 Supabase 需显式授予 authenticated / anon / service_role 角色表级权限，用户读写仍由上方 RLS 严格限制仅本人可见）
grant usage on schema public to anon, authenticated, service_role;
grant select, insert, update, delete on public.user_watchlists to authenticated, service_role;
grant usage, select on all sequences in schema public to authenticated, service_role;
grant select on public.watched_prices to anon, authenticated;
grant select, insert, update, delete on public.watched_prices to service_role;
