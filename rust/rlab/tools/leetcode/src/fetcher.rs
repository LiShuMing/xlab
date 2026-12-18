use futures::channel::oneshot;
use serde_json::Value;
use std::fmt::{Display, Error, Formatter};
use std::sync::OnceLock;
use std::time::Duration;

const PROBLEMS_URL: &str = "https://leetcode.com/api/problems/algorithms/";
const GRAPHQL_URL: &str = "https://leetcode.com/graphql";
const HTTP_TIMEOUT: Duration = Duration::from_secs(15);
const QUESTION_QUERY_STRING: &str = r#"
query questionData($titleSlug: String!) {
    question(titleSlug: $titleSlug) {
        content
        stats
        codeDefinition
        sampleTestCase
        metaData
    }
}"#;
const QUESTION_QUERY_OPERATION: &str = "questionData";

fn http_client() -> Option<&'static reqwest::Client> {
    static CLIENT: OnceLock<Option<reqwest::Client>> = OnceLock::new();
    CLIENT
        .get_or_init(|| {
            reqwest::Client::builder()
                .timeout(HTTP_TIMEOUT)
                .build()
                .ok()
        })
        .as_ref()
}

fn fetch_problem_blocking(problem_stat: &StatWithStatus) -> Option<Problem> {
    if problem_stat.paid_only {
        println!(
            "Problem {} is paid-only",
            problem_stat.stat.frontend_question_id
        );
        return None;
    }

    let title = problem_stat.stat.question_title.clone()?;
    let title_slug = problem_stat.stat.question_title_slug.clone()?;
    let client = http_client()?;

    let resp: RawProblem = match client
        .post(GRAPHQL_URL)
        .json(&Query::question_query(&title_slug))
        .send()
        .and_then(|mut r| r.json::<RawProblem>())
    {
        Ok(r) => r,
        Err(err) => {
            eprintln!(
                "Problem {} fetch failed: {err}",
                problem_stat.stat.frontend_question_id
            );
            return None;
        }
    };

    let code_definition = serde_json::from_str(&resp.data.question.code_definition).ok()?;
    let meta: Value = serde_json::from_str(&resp.data.question.meta_data).ok()?;
    let return_type = meta["return"]["type"]
        .as_str()
        .map(str::to_owned)
        .unwrap_or_else(|| meta["return"]["type"].to_string().replace('"', ""));

    Some(Problem {
        title,
        title_slug,
        code_definition,
        content: resp.data.question.content,
        sample_test_case: resp.data.question.sample_test_case,
        difficulty: problem_stat.difficulty.to_string(),
        question_id: problem_stat.stat.frontend_question_id,
        return_type,
    })
}

pub fn get_problem(frontend_question_id: u32) -> Option<Problem> {
    let problems = get_problems()?;
    let problem = problems
        .stat_status_pairs
        .iter()
        .find(|p| p.stat.frontend_question_id == frontend_question_id)?;
    fetch_problem_blocking(problem)
}

pub async fn get_problem_async(problem_stat: StatWithStatus) -> Option<Problem> {
    // Offload blocking `reqwest` 0.9 I/O onto a dedicated OS thread so the async
    // executor's worker threads are never blocked waiting on network calls.
    let (tx, rx) = oneshot::channel();
    if std::thread::Builder::new()
        .name("leetcode-fetch".into())
        .spawn(move || {
            let _ = tx.send(fetch_problem_blocking(&problem_stat));
        })
        .is_err()
    {
        return None;
    }
    rx.await.ok().flatten()
}

pub fn get_problems() -> Option<Problems> {
    let client = http_client()?;
    client.get(PROBLEMS_URL).send().ok()?.json().ok()
}

#[derive(Serialize, Deserialize)]
pub struct Problem {
    pub title: String,
    pub title_slug: String,
    pub content: String,
    #[serde(rename = "codeDefinition")]
    pub code_definition: Vec<CodeDefinition>,
    #[serde(rename = "sampleTestCase")]
    pub sample_test_case: String,
    pub difficulty: String,
    pub question_id: u32,
    pub return_type: String,
}

#[derive(Serialize, Deserialize)]
pub struct CodeDefinition {
    pub value: String,
    pub text: String,
    #[serde(rename = "defaultCode")]
    pub default_code: String,
}

#[derive(Debug, Serialize, Deserialize)]
struct Query {
    #[serde(rename = "operationName")]
    operation_name: String,
    variables: serde_json::Value,
    query: String,
}

impl Query {
    fn question_query(title_slug: &str) -> Query {
        Query {
            operation_name: QUESTION_QUERY_OPERATION.to_owned(),
            variables: json!({ "titleSlug": title_slug }),
            query: QUESTION_QUERY_STRING.to_owned(),
        }
    }
}

#[derive(Debug, Serialize, Deserialize)]
struct RawProblem {
    data: Data,
}

#[derive(Debug, Serialize, Deserialize)]
struct Data {
    question: Question,
}

#[derive(Debug, Serialize, Deserialize)]
struct Question {
    content: String,
    stats: String,
    #[serde(rename = "codeDefinition")]
    code_definition: String,
    #[serde(rename = "sampleTestCase")]
    sample_test_case: String,
    #[serde(rename = "metaData")]
    meta_data: String,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct Problems {
    user_name: String,
    num_solved: u32,
    num_total: u32,
    ac_easy: u32,
    ac_medium: u32,
    ac_hard: u32,
    pub stat_status_pairs: Vec<StatWithStatus>,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct StatWithStatus {
    pub stat: Stat,
    difficulty: Difficulty,
    paid_only: bool,
    is_favor: bool,
    frequency: u32,
    progress: u32,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct Stat {
    question_id: u32,
    #[serde(rename = "question__article__slug")]
    question_article_slug: Option<String>,
    #[serde(rename = "question__title")]
    question_title: Option<String>,
    #[serde(rename = "question__title_slug")]
    question_title_slug: Option<String>,
    #[serde(rename = "question__hide")]
    question_hide: bool,
    total_acs: u32,
    total_submitted: u32,
    pub frontend_question_id: u32,
    is_new_question: bool,
}

#[derive(Debug, Serialize, Deserialize)]
struct Difficulty {
    level: u32,
}

impl Display for Difficulty {
    fn fmt(&self, f: &mut Formatter) -> Result<(), Error> {
        match self.level {
            1 => f.write_str("Easy"),
            2 => f.write_str("Medium"),
            3 => f.write_str("Hard"),
            _ => f.write_str("Unknown"),
        }
    }
}
