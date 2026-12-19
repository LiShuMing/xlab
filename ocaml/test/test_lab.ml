open Ocaml_lab

let checks = ref 0

let check name expected actual =
  incr checks;
  if expected <> actual then failwith ("check failed: " ^ name)

let () =
  check "sum_squares" 14 (Basics.sum_squares [ 1; 2; 3 ]);
  check "empty sum" 0 (Basics.sum_squares []);
  check "empty head" None (Basics.safe_head []);
  check "polymorphic head" (Some "ocaml") (Basics.safe_head [ "ocaml" ]);
  check "division" (Ok 3) (Basics.safe_divide 7 2);
  check "zero divisor" (Error "division by zero") (Basics.safe_divide 7 0);
  check "word counts" [ ("lean", 1); ("ocaml", 2) ]
    (Basics.count_words [ "ocaml"; "lean"; "ocaml" ]);
  let open Expr in
  check "literal folding" (Int 20)
    (fold_constants (Mul (Add (Int 2, Int 3), Int 4)));
  check "lexical shadowing" (Ok 5)
    (eval [ ("x", 100) ] (Let ("x", Int 5, Var "x")));
  check "binding uses outer environment" (Ok 101)
    (eval [ ("x", 100) ] (Let ("x", Add (Var "x", Int 1), Var "x")));
  check "missing variable" (Error "unbound variable: missing")
    (eval [] (Var "missing"));
  check "multiplication does not erase errors" (Error "unbound variable: missing")
    (eval [] (fold_constants (Mul (Int 0, Var "missing"))));
  let seeds = [ Int 0; Int 2; Var "x"; Var "missing" ] in
  let expressions =
    seeds
    @ List.concat_map
        (fun left ->
          List.concat_map
            (fun right ->
              [ Add (left, right); Mul (left, right); Let ("x", left, right) ])
            seeds)
        seeds
  in
  List.iter
    (fun environment ->
      List.iter
        (fun expression ->
          check "folding preserves values and errors"
            (eval environment expression)
            (eval environment (fold_constants expression)))
        expressions)
    [ []; [ ("x", 7) ] ];
  (* Unified Rosetta WAL-KV checks *)
  let unwrap_ok name = function
    | Ok v -> v
    | Error (e : Wal_kv.wal_error) -> failwith (name ^ ": " ^ e.detail)
  in
  let s1, st = unwrap_ok "put1" (Wal_kv.put Wal_kv.empty "user:1" "alice") in
  let s2, st = unwrap_ok "put2" (Wal_kv.put st "user:2" "bob") in
  let s3, st = unwrap_ok "put3" (Wal_kv.put st "user:1" "alice-v2") in
  let s4, st = unwrap_ok "del4" (Wal_kv.delete st "user:2") in
  check "wal seqs" [ 1; 2; 3; 4 ] [ s1; s2; s3; s4 ];
  let expected_wal =
    "PUT 1 user:1 alice #73e7c4c1\n"
    ^ "PUT 2 user:2 bob #768d7ee8\n"
    ^ "PUT 3 user:1 alice-v2 #1bf9e24e\n"
    ^ "DEL 4 user:2 #c38a8355\n"
  in
  check "wal golden format" expected_wal (Wal_kv.encode_wal st);
  let replayed = unwrap_ok "replay" (Wal_kv.replay expected_wal) in
  check "mvcc seq1" (Some "alice") (Wal_kv.get_at replayed "user:1" 1);
  check "mvcc seq2" (Some "bob") (Wal_kv.get_at replayed "user:2" 2);
  check "mvcc latest deleted" None (Wal_kv.get replayed "user:2");
  check "mvcc latest live" (Some "alice-v2") (Wal_kv.get replayed "user:1");
  let _, cst = unwrap_ok "c1" (Wal_kv.put Wal_kv.empty "cfg:timeout" "30s") in
  let _, cst = unwrap_ok "c2" (Wal_kv.put cst "user:2" "bob") in
  let _, cst = unwrap_ok "c3" (Wal_kv.put cst "user:1" "alice") in
  let _, cst = unwrap_ok "c4" (Wal_kv.put cst "user:1" "alice-v2") in
  let _, cst = unwrap_ok "c5" (Wal_kv.delete cst "user:2") in
  let _, cst = unwrap_ok "c6" (Wal_kv.put cst "user:3" "carol") in
  check "scan_prefix"
    [ ("user:1", "alice-v2"); ("user:3", "carol") ]
    (Wal_kv.scan_prefix cst "user:");
  let report, compacted = Wal_kv.compact cst in
  check "compact report"
    ({ Wal_kv.before_records = 6; after_records = 3 } : Wal_kv.compact_report)
    report;
  check "post-compact user:1" (Some "alice-v2") (Wal_kv.get compacted "user:1");
  check "post-compact user:2" None (Wal_kv.get compacted "user:2");
  (match Wal_kv.replay "PUT 1 user:1 mallory #73e7c4c1\n" with
  | Error { line = Some 1; kind = Wal_kv.Checksum_mismatch; _ } -> incr checks
  | _ -> failwith "expected Checksum_mismatch on line 1");
  (match
     Wal_kv.replay
       "PUT 2 user:2 bob #768d7ee8\nPUT 1 user:1 alice #73e7c4c1\n"
   with
  | Error { line = Some 2; kind = Wal_kv.Non_monotonic_seq; _ } -> incr checks
  | _ -> failwith "expected Non_monotonic_seq on line 2");
  Printf.printf "OCaml: %d checks passed\n" !checks
