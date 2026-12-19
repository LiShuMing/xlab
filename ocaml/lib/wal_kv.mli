(** Unified zero-dependency Mini-WAL MVCC Key-Value Store in pure functional OCaml. *)

type error_kind =
  | Invalid_key
  | Invalid_value
  | Malformed_line
  | Checksum_mismatch
  | Non_monotonic_seq

type wal_error = {
  line : int option;
  kind : error_kind;
  detail : string;
}

type compact_report = {
  before_records : int;
  after_records : int;
}

type t

val empty : t
val seq : t -> int
val fnv1a_32_hex : string -> string

val put : t -> string -> string -> (int * t, wal_error) result
val delete : t -> string -> (int * t, wal_error) result

val get : t -> string -> string option
val get_at : t -> string -> int -> string option
val scan_prefix : t -> string -> (string * string) list

val encode_wal : t -> string
val compact : t -> compact_report * t
val replay : string -> (t, wal_error) result
