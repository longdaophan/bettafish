DROP VIEW IF EXISTS v_topic_crawling_stats;
DROP VIEW IF EXISTS v_daily_summary;
DROP TABLE IF EXISTS topic_news_relation;
DROP TABLE IF EXISTS crawling_tasks;
DROP TABLE IF EXISTS daily_news;
DROP TABLE IF EXISTS daily_topics;

CREATE TABLE daily_news (
 id INT NOT NULL AUTO_INCREMENT,
 news_id VARCHAR(128) NOT NULL,
 source_platform VARCHAR(32) NOT NULL,
 title VARCHAR(500) NOT NULL,
 url VARCHAR(512) DEFAULT NULL,
 description TEXT,
 extra_info TEXT,
 crawl_date DATE NOT NULL,
 rank_position INT DEFAULT NULL,
 add_ts BIGINT NOT NULL,
 last_modify_ts BIGINT NOT NULL,
 PRIMARY KEY (id),
 UNIQUE KEY uq_daily_news_natural (news_id, source_platform, crawl_date),
 KEY idx_daily_news_date (crawl_date),
 KEY idx_daily_news_platform (source_platform),
 KEY idx_daily_news_rank (rank_position)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE daily_topics (
 id INT NOT NULL AUTO_INCREMENT,
 topic_id VARCHAR(64) NOT NULL,
 topic_name VARCHAR(255) NOT NULL,
 topic_description TEXT,
 summary LONGTEXT,
 keywords TEXT,
 extract_date DATE NOT NULL,
 relevance_score FLOAT DEFAULT NULL,
 news_count INT DEFAULT 0,
 processing_status VARCHAR(16) DEFAULT 'pending',
 add_ts BIGINT NOT NULL,
 last_modify_ts BIGINT NOT NULL,
 PRIMARY KEY (id),
 UNIQUE KEY uq_daily_topics_natural (topic_id, extract_date),
 KEY idx_daily_topics_date (extract_date),
 KEY idx_daily_topics_status (processing_status),
 KEY idx_daily_topics_score (relevance_score)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE topic_news_relation (
 id INT NOT NULL AUTO_INCREMENT,
 topic_id VARCHAR(64) NOT NULL,
 news_id VARCHAR(128) NOT NULL,
 source_platform VARCHAR(32) NOT NULL,
 relation_score FLOAT DEFAULT NULL,
 extract_date DATE NOT NULL,
 news_crawl_date DATE NOT NULL,
 add_ts BIGINT NOT NULL,
 PRIMARY KEY (id),
 UNIQUE KEY uq_topic_news_natural (topic_id, news_id, source_platform, extract_date, news_crawl_date),
 KEY idx_topic_news_topic (topic_id, extract_date),
 KEY idx_topic_news_news (news_id, source_platform, news_crawl_date),
 CONSTRAINT fk_topic_news_topic FOREIGN KEY (topic_id, extract_date)
  REFERENCES daily_topics (topic_id, extract_date) ON DELETE CASCADE,
 CONSTRAINT fk_topic_news_news FOREIGN KEY (news_id, source_platform, news_crawl_date)
  REFERENCES daily_news (news_id, source_platform, crawl_date) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE crawling_tasks (
 id INT NOT NULL AUTO_INCREMENT,
 task_id VARCHAR(64) NOT NULL,
 topic_id VARCHAR(64) NOT NULL,
 topic_extract_date DATE NOT NULL,
 platform VARCHAR(32) NOT NULL,
 search_keywords TEXT NOT NULL,
 task_status VARCHAR(16) DEFAULT 'pending',
 start_time BIGINT DEFAULT NULL,
 end_time BIGINT DEFAULT NULL,
 total_crawled INT DEFAULT 0,
 success_count INT DEFAULT 0,
 error_count INT DEFAULT 0,
 error_message TEXT,
 config_params TEXT,
 scheduled_date DATE NOT NULL,
 add_ts BIGINT NOT NULL,
 last_modify_ts BIGINT NOT NULL,
 PRIMARY KEY (id),
 UNIQUE KEY uq_crawling_tasks_task_id (task_id),
 KEY idx_crawling_tasks_topic (topic_id, topic_extract_date),
 KEY idx_crawling_tasks_platform (platform),
 KEY idx_crawling_tasks_status (task_status),
 KEY idx_crawling_tasks_date (scheduled_date),
 CONSTRAINT fk_crawling_tasks_topic FOREIGN KEY (topic_id, topic_extract_date)
  REFERENCES daily_topics (topic_id, extract_date) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

ALTER TABLE xhs_note ADD COLUMN topic_id VARCHAR(64) DEFAULT NULL, ADD COLUMN crawling_task_id VARCHAR(64) DEFAULT NULL;
ALTER TABLE douyin_aweme ADD COLUMN topic_id VARCHAR(64) DEFAULT NULL, ADD COLUMN crawling_task_id VARCHAR(64) DEFAULT NULL;
ALTER TABLE kuaishou_video ADD COLUMN topic_id VARCHAR(64) DEFAULT NULL, ADD COLUMN crawling_task_id VARCHAR(64) DEFAULT NULL;
ALTER TABLE bilibili_video ADD COLUMN topic_id VARCHAR(64) DEFAULT NULL, ADD COLUMN crawling_task_id VARCHAR(64) DEFAULT NULL;
ALTER TABLE weibo_note ADD COLUMN topic_id VARCHAR(64) DEFAULT NULL, ADD COLUMN crawling_task_id VARCHAR(64) DEFAULT NULL;
ALTER TABLE tieba_note ADD COLUMN topic_id VARCHAR(64) DEFAULT NULL, ADD COLUMN crawling_task_id VARCHAR(64) DEFAULT NULL;
ALTER TABLE zhihu_content ADD COLUMN topic_id VARCHAR(64) DEFAULT NULL, ADD COLUMN crawling_task_id VARCHAR(64) DEFAULT NULL;

CREATE OR REPLACE VIEW v_topic_crawling_stats AS
SELECT
 dt.topic_id, dt.topic_name, dt.extract_date, dt.processing_status,
 COUNT(DISTINCT ct.task_id) AS total_tasks,
 COALESCE(SUM(CASE WHEN ct.task_status = 'completed' THEN 1 ELSE 0 END), 0) AS completed_tasks,
 COALESCE(SUM(CASE WHEN ct.task_status = 'failed' THEN 1 ELSE 0 END), 0) AS failed_tasks,
 COALESCE(SUM(ct.total_crawled), 0) AS total_content_crawled,
 COALESCE(SUM(ct.success_count), 0) AS total_success_count,
 COALESCE(SUM(ct.error_count), 0) AS total_error_count
FROM daily_topics dt
LEFT JOIN crawling_tasks ct
 ON dt.topic_id = ct.topic_id AND dt.extract_date = ct.topic_extract_date
GROUP BY dt.topic_id, dt.topic_name, dt.extract_date, dt.processing_status;

CREATE OR REPLACE VIEW v_daily_summary AS
SELECT
 dn.crawl_date,
 COUNT(DISTINCT dn.news_id) AS total_news,
 COUNT(DISTINCT dn.source_platform) AS platforms_covered,
 (SELECT COUNT(*) FROM daily_topics dt WHERE dt.extract_date = dn.crawl_date) AS topics_extracted,
 (SELECT COUNT(*) FROM crawling_tasks ct WHERE ct.scheduled_date = dn.crawl_date) AS tasks_created
FROM daily_news dn
GROUP BY dn.crawl_date;

CREATE INDEX idx_topic_date_status ON daily_topics (extract_date, processing_status);
CREATE INDEX idx_task_topic_platform ON crawling_tasks (topic_id, platform, task_status);
CREATE INDEX idx_news_date_platform ON daily_news (crawl_date, source_platform);
