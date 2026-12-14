CREATE TABLE IF NOT EXISTS nonces(
 collector TEXT NOT NULL, nonce TEXT NOT NULL, uploaded INTEGER NOT NULL,
 PRIMARY KEY(collector,nonce)
);
CREATE INDEX IF NOT EXISTS nonce_age ON nonces(uploaded);
CREATE TABLE IF NOT EXISTS observations(
 collector TEXT NOT NULL, ts INTEGER NOT NULL, temp REAL NOT NULL,
 humidity REAL NOT NULL, battery REAL, uploaded INTEGER NOT NULL,
 source TEXT NOT NULL CHECK(source='live'), PRIMARY KEY(collector,ts)
);
CREATE INDEX IF NOT EXISTS obs_time ON observations(ts);
CREATE TABLE IF NOT EXISTS hours(
 stamp INTEGER NOT NULL, collector TEXT NOT NULL, samples INTEGER NOT NULL,
 t0 REAL NOT NULL, t1 REAL NOT NULL, total_t REAL NOT NULL,
 h0 REAL NOT NULL, h1 REAL NOT NULL, total_h REAL NOT NULL,
 PRIMARY KEY(stamp,collector)
);
CREATE TRIGGER IF NOT EXISTS reject_conflict BEFORE INSERT ON observations
 WHEN EXISTS(SELECT 1 FROM observations WHERE collector=NEW.collector AND ts=NEW.ts
 AND (temp!=NEW.temp OR humidity!=NEW.humidity OR battery IS NOT NEW.battery OR source!=NEW.source))
 BEGIN SELECT RAISE(ABORT,'measurement_conflict'); END;
CREATE TRIGGER IF NOT EXISTS aggregate_hour AFTER INSERT ON observations
 BEGIN
 INSERT INTO hours VALUES (NEW.ts-NEW.ts%3600,NEW.collector,1,NEW.temp,NEW.temp,NEW.temp,NEW.humidity,NEW.humidity,NEW.humidity)
 ON CONFLICT(stamp,collector) DO UPDATE SET samples=samples+1,
 t0=min(t0,NEW.temp), t1=max(t1,NEW.temp), total_t=total_t+NEW.temp,
 h0=min(h0,NEW.humidity), h1=max(h1,NEW.humidity), total_h=total_h+NEW.humidity;
 END;
CREATE TABLE IF NOT EXISTS receipts(collector TEXT PRIMARY KEY, uploaded INTEGER NOT NULL);
CREATE TRIGGER IF NOT EXISTS update_receipt AFTER INSERT ON nonces
 BEGIN
 INSERT INTO receipts VALUES(NEW.collector,NEW.uploaded)
 ON CONFLICT(collector) DO UPDATE SET uploaded=max(uploaded,NEW.uploaded);
 END;
