//! Aaria Desk's "never look" list (AD-2).
//!
//! While the window in front is a password manager, a bank, a sign-in or
//! one-time-code page, or a page that shows secret keys, the client sends no
//! frame at all: not a blurred one, not a cropped one. It tells the brain why
//! (`client.state.frames_held`), so the brain starts no turn and acts on
//! nothing until a safe window is in front again and a newer frame arrives.
//!
//! The check reads only the foreground window's title and its program's file
//! name, on this machine. Neither is sent to the brain: the reason sent is a
//! fixed category word, never the title.
//!
//! Matching is deliberately broad (a false "hold" costs a moment; a false
//! "send" could put a password on the wire). Extra words can be added with
//! the `AARIA_NEVER_LOOK` environment variable (comma separated).

/// Why frames are held. Fixed words: the title itself never leaves the machine.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Reason {
    PasswordManager,
    Banking,
    SignIn,
    SecretKeys,
    UserListed,
}

impl Reason {
    /// The short text sent as `frames_held` (the protocol allows up to 200 characters).
    pub fn wire(self) -> &'static str {
        match self {
            Reason::PasswordManager => "never-look: a password manager is in front",
            Reason::Banking => "never-look: a banking or payment page is in front",
            Reason::SignIn => "never-look: a sign-in or one-time-code page is in front",
            Reason::SecretKeys => "never-look: a page with secret keys is in front",
            Reason::UserListed => "never-look: a window on your own never-look list is in front",
        }
    }
}

/// Program file names (without .exe) of password managers and the Windows
/// credential prompt.
const PASSWORD_PROGRAMS: &[&str] = &[
    "1password",
    "bitwarden",
    "keepass",
    "keepassxc",
    "lastpass",
    "dashlane",
    "keeper",
    "keeperpasswordmanager",
    "enpass",
    "roboform",
    "nordpass",
    "protonpass",
    "credentialuibroker",
];

/// Title phrases, matched case-insensitively on word boundaries.
const PASSWORD_TITLES: &[&str] = &[
    "1password",
    "bitwarden",
    "lastpass",
    "dashlane",
    "keepass",
    "keeper vault",
    "nordpass",
    "proton pass",
    "password manager",
    "saved passwords",
    "manage passwords",
];

const BANKING_TITLES: &[&str] = &[
    "netbanking",
    "net banking",
    "internet banking",
    "online banking",
    "onlinesbi",
    "retail banking",
    "corporate banking",
    "hdfc bank",
    "icici bank",
    "axis bank",
    "kotak",
    "yes bank",
    "idfc first",
    "bank of baroda",
    "punjab national bank",
    "canara bank",
    "union bank",
    "indusind",
    "federal bank",
    "au small finance",
    "state bank of india",
    "phonepe",
    "paytm",
    "google pay",
    "bhim",
    "upi pin",
    "razorpay dashboard",
    "payment gateway",
    "card details",
    "debit card",
    "credit card details",
    "demat",
    "zerodha",
    "groww",
];

const SIGN_IN_TITLES: &[&str] = &[
    "sign in",
    "sign-in",
    "signin",
    "log in",
    "login",
    "password",
    "one-time password",
    "otp",
    "verification code",
    "two-factor",
    "2fa",
    "authenticator",
    "confirm access",
    "sudo mode",
];

const SECRET_TITLES: &[&str] = &[
    "api keys",
    "api key",
    "api settings",
    "access tokens",
    "personal access tokens",
    "fine-grained tokens",
    "tokens (classic)",
    "secrets and variables",
    "environment variables",
    "doppler",
    "service_role",
    "service role key",
    "jwt secret",
    "private key",
    "recovery phrase",
    "seed phrase",
    "recovery codes",
    "ssh keys",
    "deploy keys",
    "webhook secret",
    ".env",
];

/// Lower case, every run of non letters/digits (except '.' and '_', which
/// appear in ".env" and "service_role") turned into one space, padded with
/// spaces, so a phrase matches only on word boundaries.
fn normalise(s: &str) -> String {
    let mut out = String::from(" ");
    let mut space = true;
    for c in s.chars().flat_map(char::to_lowercase) {
        if c.is_alphanumeric() || c == '.' || c == '_' {
            out.push(c);
            space = false;
        } else if !space {
            out.push(' ');
            space = true;
        }
    }
    if !space {
        out.push(' ');
    }
    out
}

fn has_phrase(norm_title: &str, phrase: &str) -> bool {
    let p = normalise(phrase);
    !p.trim().is_empty() && norm_title.contains(&p)
}

fn program_stem(program: &str) -> String {
    let file = program.rsplit(['\\', '/']).next().unwrap_or(program).to_lowercase();
    file.strip_suffix(".exe").unwrap_or(&file).to_string()
}

/// Words from `AARIA_NEVER_LOOK` (comma separated), trimmed, empty ones dropped.
pub fn user_list_from(value: Option<&str>) -> Vec<String> {
    value
        .unwrap_or("")
        .split(',')
        .map(|w| w.trim().to_string())
        .filter(|w| !w.is_empty())
        .collect()
}

/// The reason to hold frames while a window with this `title`, owned by the
/// program `program` (a file name or full path), is in front; None when it is
/// safe to look. `extra` is the user's own list (title phrases or program names).
pub fn check(title: &str, program: &str, extra: &[String]) -> Option<Reason> {
    let stem = program_stem(program);
    if PASSWORD_PROGRAMS.iter().any(|p| *p == stem) {
        return Some(Reason::PasswordManager);
    }
    let t = normalise(title);
    let any = |list: &[&str]| list.iter().any(|p| has_phrase(&t, p));
    if any(PASSWORD_TITLES) {
        return Some(Reason::PasswordManager);
    }
    if any(SECRET_TITLES) {
        return Some(Reason::SecretKeys);
    }
    if any(BANKING_TITLES) {
        return Some(Reason::Banking);
    }
    if any(SIGN_IN_TITLES) {
        return Some(Reason::SignIn);
    }
    if extra.iter().any(|w| has_phrase(&t, w) || program_stem(w) == stem) {
        return Some(Reason::UserListed);
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    fn r(title: &str, program: &str) -> Option<Reason> {
        check(title, program, &[])
    }

    #[test]
    fn password_managers_by_program_or_title() {
        assert_eq!(
            r("Vault", r"C:\Program Files\Bitwarden\Bitwarden.exe"),
            Some(Reason::PasswordManager)
        );
        assert_eq!(r("Database.kdbx", "KeePassXC.exe"), Some(Reason::PasswordManager));
        assert_eq!(
            r("Windows Security", "CredentialUIBroker.exe"),
            Some(Reason::PasswordManager)
        );
        assert_eq!(
            r("Google Password Manager - Google Chrome", "chrome.exe"),
            Some(Reason::PasswordManager)
        );
        assert_eq!(r("1Password – All Items", "msedge.exe"), Some(Reason::PasswordManager));
    }

    #[test]
    fn banks_and_payments() {
        assert_eq!(
            r("Welcome to HDFC Bank NetBanking - Microsoft Edge", "msedge.exe"),
            Some(Reason::Banking)
        );
        assert_eq!(r("OnlineSBI - Google Chrome", "chrome.exe"), Some(Reason::Banking));
        assert_eq!(r("PhonePe Business", "chrome.exe"), Some(Reason::Banking));
        assert_eq!(r("Enter UPI PIN", "msedge.exe"), Some(Reason::Banking));
    }

    #[test]
    fn sign_in_and_one_time_codes() {
        assert_eq!(
            r("Sign in to GitHub · GitHub - Microsoft Edge", "msedge.exe"),
            Some(Reason::SignIn)
        );
        assert_eq!(r("Login | MSG91", "chrome.exe"), Some(Reason::SignIn));
        assert_eq!(r("Enter OTP", "chrome.exe"), Some(Reason::SignIn));
        assert_eq!(r("Two-factor authentication", "chrome.exe"), Some(Reason::SignIn));
        assert_eq!(r("Confirm access", "msedge.exe"), Some(Reason::SignIn));
    }

    #[test]
    fn secret_key_pages() {
        assert_eq!(
            r("API Keys | Supabase - Google Chrome", "chrome.exe"),
            Some(Reason::SecretKeys)
        );
        assert_eq!(
            r("Environment Variables – insureupi – Vercel", "msedge.exe"),
            Some(Reason::SecretKeys)
        );
        assert_eq!(
            r("Personal access tokens (classic)", "msedge.exe"),
            Some(Reason::SecretKeys)
        );
        assert_eq!(r("Doppler | pranix / prd", "chrome.exe"), Some(Reason::SecretKeys));
        assert_eq!(r(".env - Visual Studio Code", "Code.exe"), Some(Reason::SecretKeys));
        assert_eq!(
            r("Secrets and variables · Actions", "chrome.exe"),
            Some(Reason::SecretKeys)
        );
    }

    #[test]
    fn ordinary_windows_are_fine() {
        for (title, program) in [
            ("Pull requests · PranixQuick/School-OS - Microsoft Edge", "msedge.exe"),
            ("Inbox - Outlook", "olk.exe"),
            ("Document1 - Word", "WINWORD.EXE"),
            ("QuickScanZ - Compare products", "chrome.exe"),
            ("Food bank volunteers - Google Docs", "chrome.exe"),
            ("Blogging tips", "chrome.exe"),
            ("Catalogue", "chrome.exe"),
            ("Bhimavaram weather", "chrome.exe"),
            ("Environment report", "chrome.exe"),
            ("", ""),
        ] {
            assert_eq!(r(title, program), None, "{title} / {program}");
        }
    }

    #[test]
    fn words_match_only_whole() {
        // "login" inside another word, "otp" inside "hotpot", "paytm" inside nothing.
        assert_eq!(r("Bloginfo", "chrome.exe"), None);
        assert_eq!(r("Hotpot recipes", "chrome.exe"), None);
        assert_eq!(r("Keeperton farm", "chrome.exe"), None);
    }

    #[test]
    fn the_users_own_list() {
        let extra = user_list_from(Some(" Tally ERP , salary sheet,, payroll.exe "));
        assert_eq!(extra, vec!["Tally ERP", "salary sheet", "payroll.exe"]);
        assert_eq!(
            check("Salary Sheet 2026 - Excel", "EXCEL.EXE", &extra),
            Some(Reason::UserListed)
        );
        assert_eq!(
            check("Anything", r"C:\apps\Payroll.exe", &extra),
            Some(Reason::UserListed)
        );
        assert_eq!(check("Budget - Excel", "EXCEL.EXE", &extra), None);
        assert!(user_list_from(None).is_empty());
    }

    #[test]
    fn the_wire_reason_never_carries_the_title() {
        let reason = r("Welcome to HDFC Bank NetBanking", "msedge.exe").unwrap();
        assert!(!reason.wire().to_lowercase().contains("hdfc"));
        assert!(reason.wire().len() <= 200);
    }
}
