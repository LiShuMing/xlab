use std::net::SocketAddr;
use std::sync::Arc;

use anyhow::Result;
use axum::body::Bytes;
use axum::extract::{DefaultBodyLimit, Path, State};
use axum::http::{header, StatusCode};
use axum::response::{IntoResponse, Response};
use axum::routing::get;
use axum::{Json, Router};
use serde_json::json;
use slatedb::Db;

use crate::store::CountingObjectStore;

/// Default maximum HTTP request body size accepted by the KV server (4 MiB).
pub const DEFAULT_MAX_BODY_BYTES: usize = 4 * 1024 * 1024;

#[derive(Clone)]
pub struct KvServerState {
    pub db: Arc<Db>,
    pub counted: Arc<CountingObjectStore>,
}

enum AppError {
    NotFound(String),
    Storage(String),
}

impl From<slatedb::Error> for AppError {
    fn from(err: slatedb::Error) -> Self {
        Self::Storage(err.to_string())
    }
}

impl IntoResponse for AppError {
    fn into_response(self) -> Response {
        match self {
            Self::NotFound(key) => (
                StatusCode::NOT_FOUND,
                Json(json!({ "error": "key not found", "key": key })),
            )
                .into_response(),
            Self::Storage(detail) => {
                tracing::error!(error = %detail, "SlateDB KV storage operation failed");
                (
                    StatusCode::INTERNAL_SERVER_ERROR,
                    Json(json!({ "error": "internal storage error" })),
                )
                    .into_response()
            }
        }
    }
}

/// Build the thin HTTP KV router backed by a single SlateDB writer + Foyer cache.
///
/// Designed as the P2 migration pattern for Python/TypeScript/Go services
/// (`lyra`, `puppis`, etc.) so multiple clients share one warm cache and group
/// commit batch without contending on OSS writer fencing.
pub fn build_router(state: KvServerState) -> Router {
    build_router_with_body_limit(state, DEFAULT_MAX_BODY_BYTES)
}

/// Build the HTTP KV router with an explicit request body limit in bytes.
pub fn build_router_with_body_limit(state: KvServerState, max_body_bytes: usize) -> Router {
    Router::new()
        .route("/health", get(health))
        .route("/metrics", get(prometheus_metrics))
        .route("/v1/stats", get(stats))
        .route("/v1/kv/{key}", get(get_kv).put(put_kv).delete(delete_kv))
        .layer(DefaultBodyLimit::max(max_body_bytes))
        .with_state(state)
}

async fn health() -> impl IntoResponse {
    (StatusCode::OK, Json(json!({ "status": "ok" })))
}

async fn prometheus_metrics(State(state): State<KvServerState>) -> impl IntoResponse {
    let s = state.counted.snapshot();
    let body = format!(
        concat!(
            "# HELP slatedb_oss_put_ops_total Total object store PUT operations.\n",
            "# TYPE slatedb_oss_put_ops_total counter\n",
            "slatedb_oss_put_ops_total {}\n",
            "# HELP slatedb_oss_put_create_ops_total Total atomic PutMode::Create CAS operations.\n",
            "# TYPE slatedb_oss_put_create_ops_total counter\n",
            "slatedb_oss_put_create_ops_total {}\n",
            "# HELP slatedb_oss_put_bytes_total Total bytes uploaded to object store.\n",
            "# TYPE slatedb_oss_put_bytes_total counter\n",
            "slatedb_oss_put_bytes_total {}\n",
            "# HELP slatedb_oss_get_ops_total Total object store GET operations.\n",
            "# TYPE slatedb_oss_get_ops_total counter\n",
            "slatedb_oss_get_ops_total {}\n",
            "# HELP slatedb_oss_get_range_ops_total Total object store range-GET operations.\n",
            "# TYPE slatedb_oss_get_range_ops_total counter\n",
            "slatedb_oss_get_range_ops_total {}\n",
            "# HELP slatedb_oss_get_bytes_total Total bytes downloaded from object store.\n",
            "# TYPE slatedb_oss_get_bytes_total counter\n",
            "slatedb_oss_get_bytes_total {}\n",
            "# HELP slatedb_oss_list_ops_total Total object store LIST operations.\n",
            "# TYPE slatedb_oss_list_ops_total counter\n",
            "slatedb_oss_list_ops_total {}\n",
            "# HELP slatedb_oss_delete_ops_total Total object store DELETE operations.\n",
            "# TYPE slatedb_oss_delete_ops_total counter\n",
            "slatedb_oss_delete_ops_total {}\n"
        ),
        s.put_ops,
        s.put_create_ops,
        s.put_bytes,
        s.get_ops,
        s.get_range_ops,
        s.get_bytes,
        s.list_ops,
        s.delete_ops,
    );
    (
        StatusCode::OK,
        [(
            header::CONTENT_TYPE,
            "text/plain; version=0.0.4; charset=utf-8",
        )],
        body,
    )
}

async fn stats(State(state): State<KvServerState>) -> impl IntoResponse {
    (StatusCode::OK, Json(state.counted.snapshot()))
}

async fn get_kv(
    State(state): State<KvServerState>,
    Path(key): Path<String>,
) -> Result<impl IntoResponse, AppError> {
    match state.db.get(key.as_bytes()).await? {
        Some(val) => Ok((StatusCode::OK, val)),
        None => Err(AppError::NotFound(key)),
    }
}

async fn put_kv(
    State(state): State<KvServerState>,
    Path(key): Path<String>,
    body: Bytes,
) -> Result<impl IntoResponse, AppError> {
    let handle = state.db.put(key.as_bytes(), &body).await?;
    handle.await_durable().await?;
    Ok((StatusCode::OK, Json(json!({ "ok": true, "key": key }))))
}

async fn delete_kv(
    State(state): State<KvServerState>,
    Path(key): Path<String>,
) -> Result<impl IntoResponse, AppError> {
    let handle = state.db.delete(key.as_bytes()).await?;
    handle.await_durable().await?;
    Ok((StatusCode::OK, Json(json!({ "ok": true, "key": key }))))
}

/// Bind and serve the HTTP KV service until Ctrl-C, then cleanly close SlateDB.
pub async fn serve_until_ctrl_c(bind: SocketAddr, state: KvServerState) -> Result<()> {
    let db = Arc::clone(&state.db);
    let listener = tokio::net::TcpListener::bind(bind).await?;
    let local_addr = listener.local_addr()?;
    tracing::info!(addr = %local_addr, "SlateDB KV HTTP server listening");
    axum::serve(listener, build_router(state))
        .with_graceful_shutdown(async {
            let _ = tokio::signal::ctrl_c().await;
        })
        .await?;
    db.close().await?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::store::build_memory_store;
    use axum::body::to_bytes;
    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    use tokio::net::TcpStream;

    async fn raw_http(addr: SocketAddr, req: &str) -> Result<String> {
        let mut stream = TcpStream::connect(addr).await?;
        stream.write_all(req.as_bytes()).await?;
        let mut buf = Vec::new();
        stream.read_to_end(&mut buf).await?;
        Ok(String::from_utf8(buf)?)
    }

    #[tokio::test]
    async fn kv_http_server_handles_crud_and_stats() -> Result<()> {
        let counted = CountingObjectStore::new(build_memory_store());
        let db = Arc::new(Db::open("srv-test", counted.clone()).await?);
        let state = KvServerState {
            db: Arc::clone(&db),
            counted,
        };

        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await?;
        let addr = listener.local_addr()?;
        let server = tokio::spawn(async move {
            let _ = axum::serve(listener, build_router(state)).await;
        });

        let put_resp = raw_http(
            addr,
            "PUT /v1/kv/hello HTTP/1.1\r\nHost: localhost\r\nContent-Length: 5\r\nConnection: close\r\n\r\nworld",
        )
        .await?;
        assert!(put_resp.starts_with("HTTP/1.1 200"));

        let get_resp = raw_http(
            addr,
            "GET /v1/kv/hello HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n",
        )
        .await?;
        assert!(get_resp.starts_with("HTTP/1.1 200"));
        assert!(get_resp.ends_with("world"));

        let del_resp = raw_http(
            addr,
            "DELETE /v1/kv/hello HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n",
        )
        .await?;
        assert!(del_resp.starts_with("HTTP/1.1 200"));

        let missing_resp = raw_http(
            addr,
            "GET /v1/kv/hello HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n",
        )
        .await?;
        assert!(missing_resp.starts_with("HTTP/1.1 404"));

        let stats_resp = raw_http(
            addr,
            "GET /v1/stats HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n",
        )
        .await?;
        assert!(stats_resp.starts_with("HTTP/1.1 200"));
        assert!(stats_resp.contains("put_ops"));

        let metrics_resp = raw_http(
            addr,
            "GET /metrics HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n",
        )
        .await?;
        assert!(metrics_resp.starts_with("HTTP/1.1 200"));
        assert!(metrics_resp.contains("slatedb_oss_put_ops_total"));

        server.abort();
        db.close().await?;
        Ok(())
    }

    #[tokio::test]
    async fn kv_http_server_rejects_oversized_body() -> Result<()> {
        let counted = CountingObjectStore::new(build_memory_store());
        let db = Arc::new(Db::open("srv-limit-test", counted.clone()).await?);
        let state = KvServerState {
            db: Arc::clone(&db),
            counted,
        };

        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await?;
        let addr = listener.local_addr()?;
        let server = tokio::spawn(async move {
            let _ = axum::serve(listener, build_router_with_body_limit(state, 4)).await;
        });

        let resp = raw_http(
            addr,
            "PUT /v1/kv/big HTTP/1.1\r\nHost: localhost\r\nContent-Length: 5\r\nConnection: close\r\n\r\n12345",
        )
        .await?;
        assert!(
            resp.starts_with("HTTP/1.1 413"),
            "expected 413 Payload Too Large, got: {resp}"
        );

        server.abort();
        db.close().await?;
        Ok(())
    }

    #[tokio::test]
    async fn app_error_storage_hides_internal_details() -> Result<()> {
        let resp = AppError::Storage("secret bucket path /internal/wal/001".into()).into_response();
        assert_eq!(resp.status(), StatusCode::INTERNAL_SERVER_ERROR);
        let body = to_bytes(resp.into_body(), 1024).await?;
        let text = String::from_utf8(body.to_vec())?;
        assert!(text.contains("internal storage error"));
        assert!(!text.contains("secret bucket path"));
        Ok(())
    }
}
