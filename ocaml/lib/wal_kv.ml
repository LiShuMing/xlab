module StringMap = Map.Make (String)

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

type op =
  | Put of string * string
  | Del of string

type record = {
  seq : int;
  op : op;
}

type t = {
  seq : int;
  wal_rev : record list;
  (* Each key maps to a reverse-chronological list of (seq, value option). *)
  history : (int * string option) list StringMap.t;
}

let ( let* ) = Result.bind

let empty = { seq = 0; wal_rev = []; history = StringMap.empty }

let seq store = store.seq

let fnv1a_32_hex payload =
  let hash = ref 0x811c9dc5l in
  let prime = 0x01000193l in
  for i = 0 to String.length payload - 1 do
    let b = Int32.of_int (Char.code (String.unsafe_get payload i)) in
    hash := Int32.mul (Int32.logxor !hash b) prime
  done;
  Printf.sprintf "%08lx" !hash

let has_char_matching pred s =
  let n = String.length s in
  let rec loop i =
    if i >= n then false else if pred s.[i] then true else loop (i + 1)
  in
  loop 0

let validate_key ?line key =
  if
    String.length key = 0
    || has_char_matching
         (function ' ' | '\t' | '\r' | '\n' | '#' -> true | _ -> false)
         key
  then Error { line; kind = Invalid_key; detail = "invalid key: " ^ key }
  else Ok ()

let validate_value ?line value =
  if has_char_matching (function '\r' | '\n' | '#' -> true | _ -> false) value
  then Error { line; kind = Invalid_value; detail = "value contains forbidden char" }
  else Ok ()

let encode_record rec_ =
  let payload =
    match rec_.op with
    | Put (k, v) -> Printf.sprintf "PUT %d %s %s" rec_.seq k v
    | Del k -> Printf.sprintf "DEL %d %s" rec_.seq k
  in
  payload ^ " #" ^ fnv1a_32_hex payload

let apply store rec_ =
  let key, value_opt =
    match rec_.op with Put (k, v) -> (k, Some v) | Del k -> (k, None)
  in
  let prev =
    match StringMap.find_opt key store.history with Some vs -> vs | None -> []
  in
  {
    seq = rec_.seq;
    wal_rev = rec_ :: store.wal_rev;
    history = StringMap.add key ((rec_.seq, value_opt) :: prev) store.history;
  }

let put store key value =
  let* () = validate_key key in
  let* () = validate_value value in
  let next_seq = store.seq + 1 in
  let next_store = apply store { seq = next_seq; op = Put (key, value) } in
  Ok (next_seq, next_store)

let delete store key =
  let* () = validate_key key in
  let next_seq = store.seq + 1 in
  let next_store = apply store { seq = next_seq; op = Del key } in
  Ok (next_seq, next_store)

let get_at store key snapshot_seq =
  match StringMap.find_opt key store.history with
  | None -> None
  | Some versions ->
      let rec find = function
        | [] -> None
        | (s, v_opt) :: _ when s <= snapshot_seq -> v_opt
        | _ :: rest -> find rest
      in
      find versions

let get store key = get_at store key store.seq

let starts_with ~prefix s =
  let plen = String.length prefix in
  String.length s >= plen && String.sub s 0 plen = prefix

let scan_prefix store prefix =
  StringMap.fold
    (fun key versions acc ->
      if starts_with ~prefix key then
        match versions with (_, Some v) :: _ -> (key, v) :: acc | _ -> acc
      else acc)
    store.history []
  |> List.rev

let encode_wal store =
  store.wal_rev |> List.rev
  |> List.map (fun r -> encode_record r ^ "\n")
  |> String.concat ""

let compact store =
  let before_records = List.length store.wal_rev in
  let live = scan_prefix store "" in
  let fresh =
    List.fold_left
      (fun acc (k, v) ->
        match put acc k v with Ok (_, next) -> next | Error _ -> acc)
      empty live
  in
  let report = { before_records; after_records = List.length fresh.wal_rev } in
  (report, fresh)

let rfind_hash_sep s =
  let rec loop i =
    if i < 0 then None
    else if s.[i] = ' ' && i + 1 < String.length s && s.[i + 1] = '#' then
      Some i
    else loop (i - 1)
  in
  loop (String.length s - 2)

let split_once_space s =
  match String.index_opt s ' ' with
  | None -> None
  | Some i ->
      Some (String.sub s 0 i, String.sub s (i + 1) (String.length s - i - 1))

let parse_line line_no line =
  let fail kind detail = Error { line = Some line_no; kind; detail } in
  match rfind_hash_sep line with
  | None -> fail Malformed_line "missing ' #crc'"
  | Some sep ->
      let payload = String.sub line 0 sep in
      let got_crc = String.sub line (sep + 2) (String.length line - sep - 2) in
      if String.length got_crc <> 8 then
        fail Malformed_line "crc must be 8 hex chars"
      else
        let want_crc = fnv1a_32_hex payload in
        if got_crc <> want_crc then
          fail Checksum_mismatch ("got " ^ got_crc ^ ", want " ^ want_crc)
        else
          match split_once_space payload with
          | None -> fail Malformed_line "missing seq"
          | Some (op_str, rest) -> (
              match split_once_space rest with
              | None -> fail Malformed_line "missing key"
              | Some (seq_str, after_seq) -> (
                  match int_of_string_opt seq_str with
                  | Some s when s > 0 -> (
                      match op_str with
                      | "PUT" -> (
                          match split_once_space after_seq with
                          | None -> fail Malformed_line "PUT missing value"
                          | Some (key, value) ->
                              let* () = validate_key ~line:line_no key in
                              let* () = validate_value ~line:line_no value in
                              Ok { seq = s; op = Put (key, value) })
                      | "DEL" ->
                          let* () = validate_key ~line:line_no after_seq in
                          Ok { seq = s; op = Del after_seq }
                      | other -> fail Malformed_line ("unknown op " ^ other))
                  | _ -> fail Malformed_line ("invalid seq " ^ seq_str)))

let strip_cr s =
  let n = String.length s in
  if n > 0 && s.[n - 1] = '\r' then String.sub s 0 (n - 1) else s

let replay wal_text =
  let lines = String.split_on_char '\n' wal_text in
  let rec loop line_no store = function
    | [] -> Ok store
    | raw :: rest ->
        let line = strip_cr raw in
        if String.trim line = "" then loop (line_no + 1) store rest
        else
          let* rec_ = parse_line line_no line in
          if rec_.seq <= store.seq then
            Error
              {
                line = Some line_no;
                kind = Non_monotonic_seq;
                detail = Printf.sprintf "seq %d <= %d" rec_.seq store.seq;
              }
          else loop (line_no + 1) (apply store rec_) rest
  in
  loop 1 empty lines
