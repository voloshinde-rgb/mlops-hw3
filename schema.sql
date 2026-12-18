CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS tickets(id text primary key, owner text, body text, state text);
CREATE TABLE IF NOT EXISTS chunks(doc text, version int, chunk int, body text, embedding vector, primary key(doc,version,chunk));
CREATE TABLE IF NOT EXISTS facts(owner text, name text, body text, embedding vector, primary key(owner,name));
CREATE TABLE IF NOT EXISTS turns(seq bigserial primary key, owner text, room text, question text, answer text);
CREATE TABLE IF NOT EXISTS drafts(id text primary key, owner text, room text, body text, state text);
CREATE TABLE IF NOT EXISTS requests(id text primary key, owner text, room text, state text, trace jsonb);
