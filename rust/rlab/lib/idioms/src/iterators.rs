//! Zero-allocation custom `Iterator` adapters and structured `std::error::Error` types.

use std::fmt;
use std::iter::Peekable;

/// Lazy run-length encoding iterator yielding `(item, count)` pairs without intermediate buffers.
pub struct RunLengthEncode<I: Iterator> {
    inner: Peekable<I>,
}

/// Wraps any iterator over `PartialEq` items into a [`RunLengthEncode`] adapter.
pub fn run_length_encode<I>(iter: I) -> RunLengthEncode<I::IntoIter>
where
    I: IntoIterator,
    I::Item: PartialEq,
{
    RunLengthEncode {
        inner: iter.into_iter().peekable(),
    }
}

impl<I> Iterator for RunLengthEncode<I>
where
    I: Iterator,
    I::Item: PartialEq,
{
    type Item = (I::Item, usize);

    fn next(&mut self) -> Option<Self::Item> {
        let first = self.inner.next()?;
        let mut count = 1usize;
        while self.inner.peek() == Some(&first) {
            self.inner.next();
            count += 1;
        }
        Some((first, count))
    }
}

/// Structured error returned by [`parse_port`], avoiding stringly-typed errors.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ParsePortError {
    /// Input string was empty after trimming.
    Empty,
    /// Input could not be parsed as an unsigned 16-bit integer.
    InvalidNumber(String),
    /// Port `0` is disallowed for explicit listener specifications.
    ZeroPortNotAllowed,
}

impl fmt::Display for ParsePortError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Empty => write!(f, "port string must not be empty"),
            Self::InvalidNumber(raw) => write!(f, "invalid u16 port: {raw:?}"),
            Self::ZeroPortNotAllowed => write!(f, "port 0 is not allowed"),
        }
    }
}

impl std::error::Error for ParsePortError {}

/// Parses a non-zero TCP port from `raw`.
///
/// # Errors
/// Returns [`ParsePortError`] if `raw` is empty, not a valid `u16`, or equals `0`.
pub fn parse_port(raw: &str) -> Result<u16, ParsePortError> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Err(ParsePortError::Empty);
    }
    let port = trimmed
        .parse::<u16>()
        .map_err(|_| ParsePortError::InvalidNumber(trimmed.to_string()))?;
    if port == 0 {
        return Err(ParsePortError::ZeroPortNotAllowed);
    }
    Ok(port)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rle_encodes_runs_lazily() {
        let encoded: Vec<_> = run_length_encode(['a', 'a', 'b', 'c', 'c', 'c']).collect();
        assert_eq!(encoded, vec![('a', 2), ('b', 1), ('c', 3)]);

        let empty: Vec<(i32, usize)> = run_length_encode(std::iter::empty::<i32>()).collect();
        assert!(empty.is_empty());
    }

    #[test]
    fn parse_port_reports_typed_errors() {
        assert_eq!(parse_port(" 8080 "), Ok(8080));
        assert_eq!(parse_port("   "), Err(ParsePortError::Empty));
        assert_eq!(parse_port("0"), Err(ParsePortError::ZeroPortNotAllowed));
        assert_eq!(
            parse_port("99999"),
            Err(ParsePortError::InvalidNumber("99999".to_string()))
        );
    }
}
