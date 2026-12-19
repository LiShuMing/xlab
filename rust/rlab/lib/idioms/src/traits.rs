//! Compile-time Typestate builders, Generic Associated Types (GAT), and trait dispatch.

use std::marker::PhantomData;

/// Marker state: required target host has not been set yet.
pub struct MissingHost;

/// Marker state: required target host has been set; `build()` is now callable.
pub struct HasHost;

/// Typestate builder preventing construction of a [`ClientSpec`] without a host at compile time.
pub struct ClientBuilder<State> {
    host: Option<String>,
    port: u16,
    _state: PhantomData<State>,
}

/// Validated immutable client configuration produced by [`ClientBuilder<HasHost>::build`].
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ClientSpec {
    /// Target host name or IP address.
    pub host: String,
    /// Target TCP port.
    pub port: u16,
}

impl ClientBuilder<MissingHost> {
    /// Starts a new builder in the [`MissingHost`] state.
    pub fn new() -> Self {
        Self {
            host: None,
            port: 8080,
            _state: PhantomData,
        }
    }

    /// Sets the target host and advances the typestate to [`HasHost`].
    pub fn host(self, host: impl Into<String>) -> ClientBuilder<HasHost> {
        ClientBuilder {
            host: Some(host.into()),
            port: self.port,
            _state: PhantomData,
        }
    }
}

impl Default for ClientBuilder<MissingHost> {
    fn default() -> Self {
        Self::new()
    }
}

impl<S> ClientBuilder<S> {
    /// Overrides the default port (`8080`) in any builder state.
    pub fn port(mut self, port: u16) -> Self {
        self.port = port;
        self
    }
}

impl ClientBuilder<HasHost> {
    /// Finalizes the [`ClientSpec`]. Only available once [`ClientBuilder::host`] has been called.
    pub fn build(self) -> ClientSpec {
        ClientSpec {
            host: self.host.unwrap_or_default(),
            port: self.port,
        }
    }
}

/// Trait using a Generic Associated Type (GAT) to lend borrowed windows tied to `&mut self`.
pub trait LendingWindow {
    /// Borrowed item whose lifetime is tied to the borrow of `self`.
    type Window<'a>
    where
        Self: 'a;

    /// Returns the next borrowed window, or `None` when exhausted.
    fn next_window(&mut self) -> Option<Self::Window<'_>>;
}

/// Sliding window cursor over a byte slice implementing [`LendingWindow`] with zero allocation.
pub struct ByteWindows<'buf> {
    buf: &'buf [u8],
    width: usize,
    pos: usize,
}

impl<'buf> ByteWindows<'buf> {
    /// Creates a lending window cursor of `width` bytes over `buf`.
    pub fn new(buf: &'buf [u8], width: usize) -> Self {
        Self { buf, width, pos: 0 }
    }
}

impl LendingWindow for ByteWindows<'_> {
    type Window<'a>
        = &'a [u8]
    where
        Self: 'a;

    fn next_window(&mut self) -> Option<Self::Window<'_>> {
        if self.width == 0 || self.pos + self.width > self.buf.len() {
            return None;
        }
        let slice = &self.buf[self.pos..self.pos + self.width];
        self.pos += 1;
        Some(slice)
    }
}

/// Minimal trait illustrating static (`impl Metric`) vs dynamic (`&dyn Metric`) dispatch.
pub trait Metric {
    /// Numeric sample value.
    fn value(&self) -> u64;
}

/// Counter metric implementing [`Metric`].
pub struct Counter(pub u64);

impl Metric for Counter {
    fn value(&self) -> u64 {
        self.0
    }
}

/// Sums metrics via static monomorphization (`impl Metric`).
pub fn sum_static<M: Metric>(items: &[M]) -> u64 {
    items.iter().map(Metric::value).sum()
}

/// Sums heterogeneous metrics via dynamic trait-object dispatch (`&dyn Metric`).
pub fn sum_dynamic(items: &[&dyn Metric]) -> u64 {
    items.iter().map(|m| m.value()).sum()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn typestate_builder_transitions_cleanly() {
        let spec = ClientBuilder::new().port(9090).host("127.0.0.1").build();
        assert_eq!(
            spec,
            ClientSpec {
                host: "127.0.0.1".to_string(),
                port: 9090,
            }
        );
    }

    #[test]
    fn gat_lending_window_iterates_without_allocation() {
        let mut cursor = ByteWindows::new(b"abcd", 2);
        let mut collected = Vec::new();
        while let Some(win) = cursor.next_window() {
            collected.push(win.to_vec());
        }
        assert_eq!(
            collected,
            vec![b"ab".to_vec(), b"bc".to_vec(), b"cd".to_vec()]
        );
    }

    #[test]
    fn static_and_dynamic_dispatch_agree() {
        let c1 = Counter(10);
        let c2 = Counter(32);
        assert_eq!(sum_static(&[Counter(10), Counter(32)]), 42);
        assert_eq!(sum_dynamic(&[&c1, &c2]), 42);
    }
}
