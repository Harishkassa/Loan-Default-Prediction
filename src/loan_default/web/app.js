"use strict";
// One page for customers, the team and admins. All rules are checked by the API; this page only
// shows forms and answers. Text is always added as text, never as HTML.

const HOMES = { Rent: "Rented", Mortgage: "Own, with a home loan", Own: "Own, fully paid", Other: "Other" };
const PURPOSES = {
  Education: "Education", Medical: "Medical", Personal: "Personal", Venture: "Business",
  Homeimprovement: "Home improvement", Debtconsolidation: "Paying off other loans",
};
const TENURES = { 6: "6 months", 12: "12 months", 24: "24 months", 36: "36 months" };
const RATINGS = { A: "A (7.5%)", B: "B (11%)", C: "C (13.5%)", D: "D (15.3%)", E: "E (16.8%)", F: "F (18.4%)", G: "G (20.1%)" };
const STATUSES = {
  manual_review: ["Our team is checking it", "wait"], offered: ["Offer for you", "good"],
  rejected: ["Rejected", "bad"], declined: ["You said no", ""], expired: ["Offer expired", ""],
  running: ["Running", "good"], repaid: ["Repaid", "good"], defaulted: ["Defaulted", "bad"],
};
const TABS = {
  // A third value keeps a page out of the menu.
  nobody: {
    login: ["Log in", loginPage], register: ["Register", registerPage],
    forgot: ["Forgot password", forgotPage, true], reset: ["Set a new password", resetPage, true],
  },
  customer: { apply: ["Apply", applyPage], loans: ["My loans", loansPage], details: ["My details", detailsPage] },
  team: { reviews: ["Reviews", reviewsPage], open: ["Running loans", openLoansPage] },
  admin: { accounts: ["Team accounts", teamAccountPage] },
};

const byId = (id) => document.getElementById(id);
let token = sessionStorage.getItem("token"); // gone when the browser tab is closed
let user = null;
let latestShow = 0;
let resetEmail = ""; // kept between asking for a code and using it

// --- Small helpers -----------------------------------------------------------

function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (name === "onclick") node.addEventListener("click", value);
    else if (value === true) node.setAttribute(name, "");
    else if (value !== false && value != null) node.setAttribute(name, value);
  }
  node.append(...children.filter((child) => child != null));
  return node;
}

const money = (value) => "₹" + value.toLocaleString("en-IN", { maximumFractionDigits: 2 });
// A moment is shown as the day in India; a plain date must not move to another day.
const day = (value) =>
  new Date(value).toLocaleDateString("en-IN", {
    day: "numeric", month: "short", year: "numeric", timeZone: value.length > 10 ? "Asia/Kolkata" : "UTC",
  });
const todayInIndia = () => new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });

function details(rows) {
  return el("dl", {}, ...rows.filter(([, value]) => value != null)
    .flatMap(([name, value]) => [el("dt", {}, name), el("dd", {}, String(value))]));
}

class Problem extends Error {
  constructor(list) {
    super("The API refused the request");
    this.list = list;
  }
}

async function api(method, path, body) {
  const options = { method, headers: {} };
  if (token) options.headers.Authorization = `Bearer ${token}`;
  if (body instanceof URLSearchParams) options.body = body;
  else if (body) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  let answer, data;
  try {
    answer = await fetch(path, options);
    data = await answer.json();
  } catch {
    throw new Problem([{ field: null, message: "The server does not answer. Please try again." }]);
  }
  if (answer.status === 401 && token) logOut("Please log in again.");
  if (!answer.ok) throw new Problem(data.detail);
  return data;
}

function confirmFirst(question, yes) {
  const dialog = byId("confirm");
  byId("question").textContent = question;
  byId("confirm-yes").textContent = yes;
  dialog.showModal();
  // Not the "close" event: in a background tab it can come much later.
  return new Promise((resolve) => {
    dialog.querySelector("form").onsubmit = (event) => resolve(event.submitter?.value === "yes");
    dialog.oncancel = () => resolve(false); // Escape
  });
}

// --- Forms -------------------------------------------------------------------

let fieldNumber = 0;

function field(label, name, attributes = {}, hint = null) {
  const id = `field-${++fieldNumber}`;
  const { options, value, ...rest } = attributes;
  const input = el(options ? "select" : "input", {
    id, name, required: true, "aria-describedby": `${id}-problem`, ...rest,
  });
  if (options) {
    if (value == null) input.append(el("option", { value: "" }, "Choose…"));
    for (const [key, text] of Object.entries(options)) input.append(el("option", { value: key }, text));
  }
  if (value != null) input.value = value;
  return el("div", { class: "field" }, el("label", { for: id }, label), input,
    hint && el("p", { class: "hint" }, hint), el("p", { class: "problem", id: `${id}-problem` }));
}

// An input, with a checkbox for "I have none" that switches the input off.
function fieldOrNone(wrapped, name, label, checked = false) {
  const box = el("input", { type: "checkbox", name });
  const input = wrapped.querySelector("input");
  const update = () => {
    input.disabled = box.checked;
    if (box.checked) input.value = "";
  };
  box.checked = checked;
  box.addEventListener("change", update);
  update();
  wrapped.querySelector(".problem").before(el("label", { class: "check" }, box, label));
  return wrapped;
}

function yesOrNo(question, name) {
  const choice = (value, text) =>
    el("label", { class: "check" }, el("input", { type: "radio", name, value, required: true }), text);
  return el("fieldset", {}, el("legend", {}, question), choice("true", "Yes"), choice("false", "No"),
    el("p", { class: "problem" }));
}

function readForm(form) {
  const values = {};
  for (const input of form.elements) {
    if (!input.name || input.disabled) continue;
    if (input.type === "checkbox") values[input.name] = input.checked;
    else if (input.type === "radio") { if (input.checked) values[input.name] = input.value === "true"; }
    else if (input.value === "") values[input.name] = null;
    else values[input.name] = input.type === "number" ? Number(input.value) : input.value;
  }
  return values;
}

function showProblems(form, error) {
  if (!(error instanceof Problem)) throw error;
  const general = [];
  for (const { field: name, message } of error.list) {
    const text = message.replace(/^Value error, /, "");
    const input = name && form.elements[name];
    const first = input instanceof RadioNodeList ? input[0] : input;
    if (first) {
      first.closest(".field, fieldset").querySelector(".problem").textContent = text;
      first.setAttribute("aria-invalid", "true");
    } else general.push(text);
  }
  form.querySelector(":scope > .problem").textContent = general.join(". ");
  form.querySelector("[aria-invalid]")?.focus();
}

// `actions` is a list of [button text, what to do with the values, plain?]. A plain button (reject,
// say no) works even if a field is wrong.
function makeForm(fields, actions) {
  const buttons = actions.map(([text, , plain]) => el("button", { class: plain && "plain", formnovalidate: plain }, text));
  const form = el("form", {}, ...fields, el("p", { class: "problem", role: "alert" }),
    el("div", { class: "buttons" }, ...buttons));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    for (const text of form.querySelectorAll(".problem")) text.textContent = "";
    for (const input of form.querySelectorAll("[aria-invalid]")) input.removeAttribute("aria-invalid");
    const pressed = Math.max(buttons.indexOf(event.submitter), 0);
    for (const button of buttons) button.disabled = true; // no double click
    try {
      await actions[pressed][1](readForm(form));
    } catch (error) {
      showProblems(form, error);
    } finally {
      for (const button of buttons) button.disabled = false;
    }
  });
  return form;
}

// --- Moving between pages ----------------------------------------------------

async function show(name, notice = null) {
  const mine = ++latestShow;
  const tabs = TABS[user ? user.role : "nobody"];
  const label = byId("notice");
  label.hidden = !notice;
  label.textContent = notice ?? "";
  byId("tabs").replaceChildren(...Object.entries(tabs).filter(([, [, , hidden]]) => !hidden).map(([key, [text]]) =>
    el("button", { type: "button", "aria-current": key === name && "page", onclick: () => show(key) }, text)));
  byId("account").replaceChildren(...(user
    ? [user.customer_id ?? user.email, el("button", { type: "button", class: "plain", onclick: () => logOut() }, "Log out")]
    : []));
  let content;
  try {
    content = await tabs[name][1]();
  } catch (error) {
    if (!(error instanceof Problem)) throw error;
    content = [el("p", { class: "problem" }, error.list.map((p) => p.message).join(". "))];
  }
  // A slower earlier page must not replace the one opened after it.
  if (mine === latestShow) byId("main").replaceChildren(el("h1", {}, tabs[name][0]), ...content);
}

async function start(notice = null) {
  user = token ? await api("GET", "/me") : null;
  await show(Object.keys(TABS[user ? user.role : "nobody"])[0], notice);
}

function logOut(notice = null) {
  token = user = null;
  sessionStorage.removeItem("token");
  show("login", notice);
}

async function logIn(name, password, notice = null) {
  const answer = await api("POST", "/login", new URLSearchParams({ username: name, password }));
  token = answer.access_token;
  sessionStorage.setItem("token", token);
  await start(notice);
}

// --- Nobody logged in --------------------------------------------------------

function loginPage() {
  return [el("div", { class: "card" }, makeForm([
    field("Email or customer ID", "name", { autocomplete: "username" }),
    field("Password", "password", { type: "password", autocomplete: "current-password" }),
  ], [["Log in", (values) => logIn(values.name, values.password)]]),
  el("p", {}, el("button", { type: "button", class: "plain", onclick: () => show("forgot") }, "Forgot password?")))];
}

function forgotPage() {
  return [el("div", { class: "card" },
    el("p", {}, "We will email you a code to set a new password."),
    makeForm([field("Your registered email", "email", { type: "email", autocomplete: "email" })], [
      ["Send the code", async (values) => {
        await api("POST", "/forgot-password", values);
        resetEmail = values.email;
        await show("reset", "If this email is registered, a code is on its way. It works for 10 minutes.");
      }],
      ["Back", () => show("login"), true],
    ]))];
}

function resetPage() {
  return [el("div", { class: "card" }, makeForm([
    field("Your registered email", "email", { type: "email", autocomplete: "username", value: resetEmail || null }),
    field("Code from the email", "code", { autocomplete: "one-time-code" }, "Like ABCD-2345"),
    field("New password", "new_password", { type: "password", minlength: 8, maxlength: 128, autocomplete: "new-password" }, "At least 8 characters"),
  ], [
    ["Change password", async (values) => {
      await api("POST", "/reset-password", values);
      resetEmail = "";
      await show("login", "Your password is changed. Please log in.");
    }],
    ["Send a new code", () => show("forgot"), true],
  ]))];
}

function creditField(year = null, never = false) {
  return fieldOrNone(
    field("Year of your first loan or credit card", "first_credit_year",
      { type: "number", min: 1900, max: todayInIndia().slice(0, 4), value: year }),
    "never_had_credit", "I never had a loan or a credit card", never);
}

function registerPage() {
  return [el("div", { class: "card" }, makeForm([
    field("Email", "email", { type: "email", autocomplete: "email" }),
    field("Mobile number", "phone", { type: "tel", autocomplete: "tel" }, "10 digits"),
    field("Password", "password", { type: "password", minlength: 8, maxlength: 128, autocomplete: "new-password" }, "At least 8 characters"),
    field("Date of birth", "date_of_birth", { type: "date", max: todayInIndia() }, "You must be at least 21. This can't be changed later."),
    field("Home", "home_ownership", { options: HOMES }),
    field("Years in a job", "employment_length", { type: "number", min: 0, step: "0.1" }, "Write 0 if you don't work"),
    field("Yearly income (₹)", "income", { type: "number", min: 1, step: "0.01" }),
    creditField(),
    yesOrNo("Have you ever failed to repay a loan?", "defaulted_before"),
  ], [["Register", async (values) => {
    const account = await api("POST", "/register", values);
    await logIn(account.customer_id, values.password,
      `Welcome! Your customer ID is ${account.customer_id}. You can log in with it or with your email.`);
  }]]))];
}

// --- Customer ----------------------------------------------------------------

const missingDetails = (profile) =>
  !profile.date_of_birth || (!profile.first_credit_year && !profile.never_had_credit);

async function applyPage() {
  const [profile, loans] = await Promise.all([api("GET", "/me/profile"), api("GET", "/applications")]);
  const message = (text, button, tab) => [el("div", { class: "card" }, el("p", {}, text),
    el("button", { type: "button", onclick: () => show(tab) }, button))];

  const open = loans.find((loan) => ["manual_review", "offered", "running"].includes(loan.status));
  if (open?.status === "running") return message("Please repay your current loan first. You can have one loan at a time.", "See my loans", "loans");
  if (open?.status === "offered") return message("You have an offer waiting for your answer.", "See the offer", "loans");
  if (open) return message("Our team is still checking your last application.", "See my loans", "loans");
  const wait = loans.find((loan) => loan.may_apply_again_at && new Date(loan.may_apply_again_at) > new Date());
  if (wait) return message(`You can apply again on ${day(wait.may_apply_again_at)}.`, "See my loans", "loans");
  if (missingDetails(profile)) return message("Please fill in your missing details first.", "Fill in my details", "details");

  return [el("div", { class: "card" }, makeForm([
    field("Loan amount (₹)", "loan_amount", { type: "number", min: 1, step: "0.01" },
      "Usually at most 25% of your yearly income. If you ask for more, we offer less."),
    field("What is it for?", "loan_intent", { options: PURPOSES }),
    field("Pay back in", "tenure_months", { options: TENURES }, "One instalment every month"),
    fieldOrNone(field("CIBIL score", "cibil_score", { type: "number", min: 300, max: 900 }, "300 to 900"),
      "no_cibil_score", "I don't have a CIBIL score"),
    el("p", {}, "Please check that these are still correct:"),
    field("Yearly income (₹)", "income", { type: "number", min: 1, step: "0.01", value: profile.income }),
    field("Years in a job", "employment_length",
      { type: "number", min: 0, step: "0.1", value: profile.employment_length }, "Write 0 if you don't work"),
  ], [["Apply", async (values) => {
    await api("POST", "/applications", { ...values, tenure_months: Number(values.tenure_months) });
    await show("loans", "Your application is saved. The result is below.");
  }]]))];
}

function loanMessage(loan) {
  if (loan.status === "manual_review") return "We will show the result here. You don't need to do anything.";
  if (loan.status === "offered") {
    const less = loan.offered_amount < loan.requested_amount
      ? `You asked for ${money(loan.requested_amount)}. We can offer ${money(loan.offered_amount)}. ` : "";
    return `${less}Please answer before ${day(loan.offer_ends_at)}.`;
  }
  if (loan.status === "rejected") return `You can apply again on ${day(loan.may_apply_again_at)}.`;
  if (loan.status === "expired") return "The offer was not answered in 7 days. You can apply again.";
  return null;
}

function loanCard(loan) {
  const [status, look] = STATUSES[loan.status];
  const message = loanMessage(loan);
  const card = el("div", { class: "card" },
    el("div", { class: "card-top" },
      el("h2", {}, `${PURPOSES[loan.loan_intent]}: ${money(loan.offered_amount ?? loan.requested_amount)}`),
      el("span", { class: `status ${look}` }, status)),
    message && el("p", {}, message),
    details([
      ["Applied", loan.applied_at ? day(loan.applied_at) : "Old loan, date not known"],
      ["Interest", loan.interest_rate != null ? `${loan.interest_rate}% a year` : null],
      ["Pay back in", TENURES[loan.tenure_months]],
      ["Started", loan.loan_start_date && day(loan.loan_start_date)],
      ["CIBIL score", loan.cibil_score],
    ]));
  if (loan.status !== "offered") return card;

  const answer = async (accept) => {
    const question = accept
      ? `Take the loan of ${money(loan.offered_amount)} at ${loan.interest_rate}% a year? It starts today.`
      : "Say no to this offer? You can't take it back.";
    if (!(await confirmFirst(question, accept ? "Yes, take the loan" : "Say no"))) return;
    const now = await api("POST", `/applications/${loan.id}/answer`, { accept });
    const notices = { running: "Your loan has started.", declined: "You said no to the offer.", expired: "Sorry, this offer has expired." };
    await show("loans", notices[now.status]);
  };
  card.append(makeForm([], [["Accept", () => answer(true)], ["Say no", () => answer(false), true]]));
  return card;
}

async function loansPage() {
  const loans = await api("GET", "/applications");
  return loans.length ? loans.map(loanCard) : [el("p", {}, "You have not applied for a loan yet.")];
}

async function detailsPage() {
  const profile = await api("GET", "/me/profile");
  const born = profile.date_of_birth;
  return [el("div", { class: "card" },
    details([
      ["Customer ID", profile.customer_id],
      ["Email", user.email],
      ["Mobile number", user.phone],
      ["Date of birth", born && day(born)],
    ]),
    makeForm([
      born ? null : field("Date of birth", "date_of_birth", { type: "date", max: todayInIndia(), required: false }, "This can't be changed later."),
      field("Home", "home_ownership", { options: HOMES, value: profile.home_ownership }),
      field("Years in a job", "employment_length",
        { type: "number", min: 0, step: "0.1", value: profile.employment_length, required: profile.employment_length != null },
        "Write 0 if you don't work"),
      field("Yearly income (₹)", "income", { type: "number", min: 1, step: "0.01", value: profile.income }),
      creditField(profile.first_credit_year, profile.never_had_credit),
    ].filter(Boolean), [["Save", async (values) => {
      // Only what changed is sent.
      const changes = Object.fromEntries(
        Object.entries(values).filter(([name, value]) => value != null && value !== profile[name]));
      if ("first_credit_year" in changes) delete changes.never_had_credit;
      if (!Object.keys(changes).length) return show("details", "Nothing was changed.");
      await api("PATCH", "/me/profile", changes);
      await show("details", "Your details are saved.");
    }]]))];
}

// --- Team --------------------------------------------------------------------

function reviewCard(review) {
  const noScore = review.cibil_score == null;
  const decide = async (values, approve) => {
    const amount = values.amount ?? review.normal_amount;
    const question = approve
      ? `Offer ${money(amount)} to ${review.customer_id}? This can't be undone.`
      : `Reject ${review.customer_id}? They must wait 30 days. This can't be undone.`;
    if (!(await confirmFirst(question, approve ? "Make the offer" : "Reject"))) return;
    const form = approve ? { approve, amount, ...(noScore && { rating: values.rating }) } : { approve };
    await api("POST", `/reviews/${review.id}`, form);
    await show("reviews", `${review.customer_id}: ${approve ? "offer made" : "rejected"}.`);
  };
  return el("div", { class: "card" },
    el("div", { class: "card-top" }, el("h2", {}, review.customer_id),
      el("span", { class: "status wait" }, review.reasons.join(", "))),
    details([
      ["Email", review.email], ["Mobile number", review.phone],
      ["Asked for", `${money(review.requested_amount)} for ${PURPOSES[review.loan_intent]}, ${TENURES[review.tenure_months]}`],
      ["Applied", day(review.applied_at)],
      ["Yearly income", money(review.income)],
      ["CIBIL score", noScore ? "None" : `${review.cibil_score} (rating ${review.internal_credit_rating}, ${review.interest_rate}%)`],
      ["Age", review.age], ["Years in a job", review.employment_length],
      ["Home", HOMES[review.home_ownership]],
      ["Credit history", `${review.credit_history_length} years`],
      ["Past defaults", review.past_defaults],
      ["Model's rough score", `${review.rough_score.toFixed(2)} (the model rejects from ${review.threshold}). Only a guide.`],
    ]),
    makeForm([
      field("Amount to offer (₹)", "amount",
        { type: "number", min: 1, max: review.largest_amount, step: "0.01", value: review.normal_amount },
        `Normal: ${money(review.normal_amount)}. At most: ${money(review.largest_amount)}.`),
      noScore ? field("Rating", "rating", { options: RATINGS, value: "E" }, "Gives the interest rate") : null,
    ].filter(Boolean), [
      ["Approve", (values) => decide(values, true)],
      ["Reject", (values) => decide(values, false), true],
    ]));
}

async function reviewsPage() {
  const reviews = await api("GET", "/reviews");
  return reviews.length ? reviews.map(reviewCard) : [el("p", {}, "No application is waiting.")];
}

function openLoanCard(loan) {
  const unpaid = loan.status === "defaulted";
  const today = todayInIndia();
  const form = unpaid
    ? makeForm([field("Paid back on", "repaid_on", { type: "date", max: today })], [["Default was paid back", async (values) => {
      if (!(await confirmFirst(`${loan.customer_id} paid the default back on ${day(values.repaid_on)}? This can't be undone.`, "Yes, save"))) return;
      await api("POST", `/loans/${loan.id}/default-repaid`, values);
      await show("open", `${loan.customer_id}: default paid back. They may apply again.`);
    }]])
    : makeForm([
      field("What happened?", "outcome", { options: { repaid: "Fully repaid", defaulted: "Defaulted (more than 90 days late)" } }),
      field("On which day?", "outcome_date", { type: "date", min: loan.loan_start_date, max: today },
        `A default is possible from ${day(loan.earliest_default_date)}`),
    ], [["Save the result", async (values) => {
      if (!(await confirmFirst(`Save "${values.outcome}" for ${loan.customer_id} on ${day(values.outcome_date)}? This can't be undone.`, "Yes, save"))) return;
      await api("POST", `/loans/${loan.id}/outcome`, values);
      await show("open", `${loan.customer_id}: ${values.outcome}.`);
    }]]);
  return el("div", { class: "card" },
    el("div", { class: "card-top" }, el("h2", {}, `${loan.customer_id}: ${money(loan.offered_amount)}`),
      el("span", { class: `status ${STATUSES[loan.status][1]}` }, unpaid ? "Default, not paid back" : "Running")),
    details([["Email", loan.email], ["Mobile number", loan.phone],
      ["Started", day(loan.loan_start_date)], ["Planned end", day(loan.planned_end_date)],
      ["Interest", `${loan.interest_rate}% a year`]]),
    form);
}

async function openLoansPage() {
  const loans = await api("GET", "/loans");
  return loans.length ? loans.map(openLoanCard) : [el("p", {}, "No loan is running.")];
}

// --- Admin -------------------------------------------------------------------

function teamAccountPage() {
  return [el("div", { class: "card" }, makeForm([
    field("Team member's email", "email", { type: "email", autocomplete: "off" }),
    field("Password", "password", { type: "password", minlength: 8, maxlength: 128, autocomplete: "new-password" }, "At least 8 characters. Give it to them yourself."),
  ], [["Create team account", async (values) => {
    const account = await api("POST", "/team-accounts", values);
    await show("accounts", `Team account ${account.email} created.`);
  }]]))];
}

start().catch(() => {
  if (token) show("login", "The server does not answer. Please try again.");
});
