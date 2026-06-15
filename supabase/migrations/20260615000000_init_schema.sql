-- Instagram Cold DM AI Assistant Supabase schema
-- Applies the PRD tables and adds prospects.ai_reply_failed for AI failure tracking.

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS templates (
  id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  name        TEXT NOT NULL,
  status      TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'inactive', 'archived')),
  created_at  TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS template_versions (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  template_id   UUID NOT NULL REFERENCES templates(id) ON DELETE CASCADE,
  body          TEXT NOT NULL,
  version       INTEGER NOT NULL DEFAULT 1,
  status        TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
  total_sends   INTEGER NOT NULL DEFAULT 0,
  total_seen    INTEGER NOT NULL DEFAULT 0,
  total_replies INTEGER NOT NULL DEFAULT 0,
  created_at    TIMESTAMPTZ DEFAULT NOW(),
  updated_at    TIMESTAMPTZ DEFAULT NOW()
);

ALTER TABLE template_versions ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'active';
ALTER TABLE template_versions ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT NOW();
ALTER TABLE template_versions ALTER COLUMN status SET DEFAULT 'active';
ALTER TABLE template_versions ALTER COLUMN updated_at SET DEFAULT NOW();
ALTER TABLE template_versions DROP CONSTRAINT IF EXISTS template_versions_status_check;
ALTER TABLE template_versions ADD CONSTRAINT template_versions_status_check CHECK (status IN ('active', 'archived'));

CREATE TABLE IF NOT EXISTS prospects (
  id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  instagram_username    TEXT UNIQUE NOT NULL,
  display_name          TEXT,
  instagram_user_id     TEXT UNIQUE,
  status                TEXT NOT NULL DEFAULT 'greeting_sent',
  tags                  TEXT[] DEFAULT '{}',
  active_template_id    UUID REFERENCES template_versions(id),
  greeting_sent_at      TIMESTAMPTZ,
  template_sent_at      TIMESTAMPTZ,
  first_reply_at        TIMESTAMPTZ,
  last_message_at       TIMESTAMPTZ,
  ai_active             BOOLEAN DEFAULT FALSE,
  ai_reply_failed       BOOLEAN NOT NULL DEFAULT FALSE,
  notes                 TEXT,
  created_at            TIMESTAMPTZ DEFAULT NOW()
);

ALTER TABLE prospects ADD COLUMN IF NOT EXISTS ai_reply_failed BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE prospects ALTER COLUMN ai_reply_failed SET NOT NULL;
ALTER TABLE prospects ALTER COLUMN ai_reply_failed SET DEFAULT FALSE;

CREATE TABLE IF NOT EXISTS messages (
  id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  prospect_id     UUID NOT NULL REFERENCES prospects(id) ON DELETE CASCADE,
  direction       TEXT NOT NULL CHECK (direction IN ('incoming', 'outgoing')),
  body            TEXT NOT NULL,
  instagram_msg_id TEXT,
  sent_at         TIMESTAMPTZ NOT NULL,
  seen_at         TIMESTAMPTZ,
  delivered_at    TIMESTAMPTZ,
  is_burst_group  BOOLEAN DEFAULT FALSE,
  raw_burst_parts TEXT[] DEFAULT '{}',
  created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS analytics_results (
  id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  prospect_id          UUID NOT NULL REFERENCES prospects(id) ON DELETE CASCADE,
  classification       TEXT,
  interest_level       INTEGER CHECK (interest_level BETWEEN 1 AND 5),
  buying_intent        BOOLEAN,
  key_objections       TEXT[] DEFAULT '{}',
  pain_points          TEXT[] DEFAULT '{}',
  validation_signal    TEXT CHECK (validation_signal IN ('positive', 'neutral', 'negative')),
  raw_analysis         JSONB,
  analyzed_at          TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS analytics_jobs (
  id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  status                TEXT NOT NULL DEFAULT 'idle' CHECK (status IN ('idle', 'running', 'complete', 'error')),
  started_at            TIMESTAMPTZ,
  completed_at          TIMESTAMPTZ,
  error_msg             TEXT,
  prospects_processed   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS dashboard_metrics (
  id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  total_sends           INTEGER NOT NULL DEFAULT 0,
  total_seen            INTEGER NOT NULL DEFAULT 0,
  total_replies         INTEGER NOT NULL DEFAULT 0,
  total_engaged         INTEGER NOT NULL DEFAULT 0,
  total_interested      INTEGER NOT NULL DEFAULT 0,
  total_converted       INTEGER NOT NULL DEFAULT 0,
  reply_rate            NUMERIC(5,2) NOT NULL DEFAULT 0,
  conversion_rate       NUMERIC(5,2) NOT NULL DEFAULT 0,
  market_demand_signal  TEXT,
  last_updated_at       TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_prospects_status ON prospects(status);
CREATE INDEX IF NOT EXISTS idx_prospects_ai_active ON prospects(ai_active);
CREATE INDEX IF NOT EXISTS idx_prospects_ai_reply_failed ON prospects(ai_reply_failed);
CREATE INDEX IF NOT EXISTS idx_prospects_last_message_at ON prospects(last_message_at DESC);
CREATE INDEX IF NOT EXISTS idx_messages_prospect_id ON messages(prospect_id);
CREATE INDEX IF NOT EXISTS idx_messages_sent_at ON messages(sent_at DESC);
CREATE INDEX IF NOT EXISTS idx_messages_prospect_sent_at ON messages(prospect_id, sent_at DESC);
CREATE INDEX IF NOT EXISTS idx_template_versions_template_id ON template_versions(template_id);
CREATE INDEX IF NOT EXISTS idx_analytics_results_prospect_id ON analytics_results(prospect_id);
CREATE INDEX IF NOT EXISTS idx_analytics_results_analyzed_at ON analytics_results(analyzed_at DESC);
CREATE INDEX IF NOT EXISTS idx_analytics_jobs_status ON analytics_jobs(status);

CREATE UNIQUE INDEX IF NOT EXISTS idx_messages_instagram_msg_id_unique
  ON messages(instagram_msg_id)
  WHERE instagram_msg_id IS NOT NULL;
