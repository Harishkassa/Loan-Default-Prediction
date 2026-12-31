"use strict";
// One page for customers, the team and admins. All rules are checked by the API; this page only
// shows forms and answers. Text is always added as text, never as HTML. The numbers of the loan rules
// come from GET /rules, so they are never typed here.

const HOMES = { Rent: "Rented", Mortgage: "Own, with a home loan", Own: "Own, fully paid", Other: "Other" };
const PURPOSES = {
  Education: "Education", Medical: "Medical", Personal: "Personal", Venture: "Business",
  Homeimprovement: "Home improvement", Debtconsolidation: "Paying off other loans",
};
const STATUSES = {
  manual_review: ["Under review", "wait"], offered: ["Approved: please answer", "good"],
  rejected: ["Rejected", "bad"], declined: ["Offer declined", ""], expired: ["Offer expired", ""],
  accepted: ["Accepted", "wait"], cancelled: ["Cancelled", ""],
  running: ["Running", "good"], repaid: ["Repaid", "good"], defaulted: ["Defaulted", "bad"],
};
const OUTCOMES = { repaid: "Fully repaid", defaulted: "Defaulted" };
const BROKEN = "Something went wrong on this page. Please reload it and try again.";
const TABS = {
  // A third value keeps a page out of the menu.
  nobody: {
    login: ["Log in", loginPage], register: ["Register", registerPage],
    forgot: ["Forgot password", forgotPage, true], reset: ["Set a new password", resetPage, true],
    verify: ["Confirm your email", verifyPage, true], registered: ["Registration successful", registeredPage, true],
  },
  customer: { apply: ["Apply for a loan", applyPage], loans: ["My loans", loansPage], details: ["My details", detailsPage] },
  team: { reviews: ["Reviews", reviewsPage], open: ["Running loans", openLoansPage] },
  admin: { reviews: ["Reviews", reviewsPage], open: ["Running loans", openLoansPage],
    accounts: ["Team accounts", teamAccountPage], access: ["Change an account", changeAccountPage],
    emails: ["Correct an email", correctEmailPage],
    history: ["History", historyPage] },
};

const byId = (id) => document.getElementById(id);
let token = sessionStorage.getItem("token"); // gone when the browser tab is closed
let user = null;
let rules = null; // from GET /rules, before the first page is shown
let latestShow = 0;
let newCustomer = null; // the filled-in registration form, until the account exists
let newAccount = null;
const ICONS = {
  eye: "M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12ZM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z",
  eyeOff: "M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12ZM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6ZM4 4l16 16",
  pencil: "M4 20h4L19 9l-4-4L4 16v4ZM13 7l4 4",
  lock: "M6 11h12v9H6zM8 11V8a4 4 0 0 1 8 0v3",
  tick: "M4 12l5 5L20 6",
};
let resetEmail = ""; // kept between asking for a code and using it

// --- Small helpers -----------------------------------------------------------

function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (name === "onclick") node.addEventListener("click", value);
    else if (value === true) node.setAttribute(name, "");
    else if (value !== false && value != null) node.setAttribute(name, value);
  }
  node.append(...children.filter((child) => child != null && child !== false));
  return node;
}

function icon(name) {
  const space = "http://www.w3.org/2000/svg";
  const picture = document.createElementNS(space, "svg");
  const path = document.createElementNS(space, "path");
  picture.setAttribute("viewBox", "0 0 24 24");
  picture.setAttribute("aria-hidden", "true");
  path.setAttribute("d", ICONS[name]);
  picture.append(path);
  return picture;
}

const months = (number) => `${number} months`;
const moneyTime = () =>
  `After you accept, your money is ready in ${rules.money_ready_after_days} days. Until you receive it, you can still cancel.`;
const statusOf = (status) => STATUSES[status] ?? [status, ""];
const money = (value) => value == null ? "not known" : "₹" + value.toLocaleString("en-IN", { maximumFractionDigits: 2 });
// A moment is shown as the day in India; a plain date must not move to another day.
const day = (value) => value == null ? "not known" :
  new Date(value).toLocaleDateString("en-IN", {
    day: "numeric", month: "short", year: "numeric", timeZone: value.length > 10 ? "Asia/Kolkata" : "UTC",
  });
const dayAndTime = (value) => new Date(value).toLocaleString("en-IN", {
  day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata",
});
const todayInIndia = () => new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });

function details(rows) {
  return el("dl", {}, ...rows.filter(([, value]) => value != null)
    .map(([name, value]) => el("div", {}, el("dt", {}, name), el("dd", {}, String(value)))));
}

class Problem extends Error {
  constructor(list) {
    super("The API refused the request");
    this.list = Array.isArray(list) ? list : [{ field: null, message: "The server gave no clear answer. Please try again." }];
  }
}

// What to tell the user about any error. A mistake in this page is also written to the console.
function problemsOf(error) {
  if (error instanceof Problem) return error.list;
  console.error(error);
  return [{ field: null, message: BROKEN }];
}
const problemText = (error) => problemsOf(error).map((p) => p.message).join(". ");

// One entry that can't be shown must not hide the others.
const cardsOf = (list, makeCard) => list.map((entry) => {
  try {
    return makeCard(entry);
  } catch (error) {
    console.error(error);
    return el("div", { class: "card" }, el("p", { class: "problem" }, "This entry can't be shown. Please tell us about it."));
  }
});

async function send(method, path, body) {
  const options = { method, headers: {} };
  if (token) options.headers.Authorization = `Bearer ${token}`;
  if (body instanceof URLSearchParams) options.body = body;
  else if (body) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  try {
    const answer = await fetch(path, options);
    return { answer, data: await answer.json() };
  } catch {
    throw new Problem([{ field: null, message: "The server does not answer. Please try again." }]);
  }
}

// The access token works for 15 minutes. Then this gets the next one, once for all waiting requests.
let refreshing = null;
function refreshLogin() {
  refreshing ??= send("POST", "/session/refresh", { session_id: Number(sessionStorage.getItem("session")) })
    .then(({ answer, data }) => {
      if (answer.ok) saveLogin(data);
      // Only 401 means that the login is over; anything else is a passing problem.
      else if (answer.status !== 401) throw new Problem(data.detail);
      return answer.ok;
    })
    .finally(() => { refreshing = null; });
  return refreshing;
}

async function call(method, path, body) {
  const used = token;
  let result = await send(method, path, body);
  if (result.answer.status === 401 && used) {
    if (token !== used || await refreshLogin()) result = await send(method, path, body);
    if (result.answer.status === 401) forgetLogin("Please log in again.");
  }
  if (!result.answer.ok) throw new Problem(result.data.detail);
  return result;
}

const api = async (method, path, body) => (await call(method, path, body)).data;

// One page of a long list, with buttons for the other pages.
async function pagedList(path, makeItem, empty) {
  const box = el("div");
  const load = async (page) => {
    const { answer, data } = await call("GET", `${path}?page=${page}`);
    const pages = Math.ceil(Number(answer.headers.get("X-Total-Count")) / rules.page_size);
    const go = (text, to) => el("button", { type: "button", class: "plain", disabled: to < 1 || to > pages, onclick: async () => {
      try {
        await load(to);
        window.scrollTo(0, 0);
      } catch (error) {
        box.prepend(el("p", { class: "problem", role: "alert" }, problemText(error)));
      }
    } }, text);
    box.replaceChildren(...(data.length ? cardsOf(data, makeItem) : [el("div", { class: "card" }, empty)]),
      ...(pages > 1 ? [el("div", { class: "pager" }, go("Previous", page - 1), `Page ${page} of ${pages}`, go("Next", page + 1))] : []));
  };
  await load(1);
  return [box];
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
  const { options, value, rupees, ...rest } = attributes;
  const input = el(options ? "select" : "input", {
    id, name, required: true, "aria-describedby": `${id}-problem`, ...rest,
  });
  if (options) {
    if (value == null) input.append(el("option", { value: "" }, "Choose…"));
    for (const [key, text] of Object.entries(options)) input.append(el("option", { value: key }, text));
  }
  if (value != null) input.value = value;
  if (rest.type === "number") {
    // The arrow keys and the mouse wheel must not change a number by accident.
    input.addEventListener("keydown", (event) => {
      if (["ArrowUp", "ArrowDown"].includes(event.key)) event.preventDefault();
    });
    input.addEventListener("wheel", () => input.blur(), { passive: true });
  }
  return el("div", { class: "field" }, el("label", { for: id }, label),
    el("div", { class: "box" }, rupees && el("span", { class: "prefix" }, "₹"), input,
      rest.type === "password" && eyeButton(input)),
    rupees && amountWithCommas(input),
    hint && el("p", { class: "hint" }, hint), el("p", { class: "problem", id: `${id}-problem` }));
}

function eyeButton(input) {
  const button = el("button", { type: "button", class: "eye", "aria-label": "Show password" }, icon("eye"));
  button.addEventListener("click", () => {
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    button.setAttribute("aria-label", show ? "Hide password" : "Show password");
    button.replaceChildren(icon(show ? "eyeOff" : "eye"));
  });
  return button;
}

// 7898009 is hard to read, so ₹78,98,009 is shown below it.
function amountWithCommas(input) {
  const text = el("p", { class: "live" });
  const update = () => { text.textContent = Number(input.value) >= 1000 ? money(Number(input.value)) : ""; };
  input.addEventListener("input", update);
  update();
  return text;
}

const group = (title, ...fields) =>
  el("section", { class: "group" }, el("h3", {}, title), el("div", { class: "fields" }, ...fields));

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

function yesOrNo(question, name, chosen = null) {
  const choice = (value, text) => el("label", { class: "check" },
    el("input", { type: "radio", name, value, required: true, checked: String(chosen) === value }), text);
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

// Our own messages: the browser would show them in its own language.
function checkForm(form) {
  const problems = new Map();
  for (const input of form.elements) {
    if (!input.name || problems.has(input.name) || input.validity.valid) continue;
    const { validity: wrong, type, min, max } = input;
    const isDate = type === "date";
    const limit = (value) => (isDate ? day(value) : value);
    let message = "Please check this";
    if (wrong.badInput) message = isDate ? "Please enter the full date" : "Please enter a number";
    else if (wrong.valueMissing) message = type === "radio" || input.tagName === "SELECT" ? "Please choose one" : "Please fill this in";
    else if (wrong.typeMismatch) message = "Please enter a full email address, like name@example.com";
    else if (wrong.tooShort) message = `Please use at least ${input.minLength} characters`;
    else if (wrong.rangeUnderflow) message = `Must be ${limit(min)} or ${isDate ? "later" : "more"}`;
    else if (wrong.rangeOverflow) message = `Must be ${limit(max)} or ${isDate ? "earlier" : "less"}`;
    else if (wrong.stepMismatch) message = "Please use fewer decimals";
    problems.set(input.name, message);
  }
  if (problems.size) throw new Problem([...problems].map(([name, message]) => ({ field: name, message })));
}

function showProblems(form, error) {
  const general = [];
  for (const { field: name, message } of problemsOf(error)) {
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
  const buttons = actions.map(([text, , plain]) => el("button", { class: plain && "plain" }, text));
  const form = el("form", { novalidate: true }, ...fields, el("p", { class: "problem", role: "alert" }),
    el("div", { class: "buttons" }, ...buttons));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    for (const text of form.querySelectorAll(".problem")) text.textContent = "";
    for (const input of form.querySelectorAll("[aria-invalid]")) input.removeAttribute("aria-invalid");
    const pressed = Math.max(buttons.indexOf(event.submitter), 0);
    for (const button of buttons) button.disabled = true; // no double click
    try {
      if (!actions[pressed][2]) checkForm(form);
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

const myPages = () => TABS[user ? user.role : "nobody"];

// The page's name is in the address (#loans), so back, forward, refresh and saved links work.
function pageInAddress() {
  const name = location.hash.slice(1);
  if (!Object.hasOwn(myPages(), name)) return Object.keys(myPages())[0];
  // These two need what was typed before them, and a refresh forgets it.
  if (name === "verify" && !newCustomer) return "register";
  if (name === "registered" && !newAccount) return "login";
  return name;
}

function tell(notice, bad = false) {
  const label = byId("notice");
  label.hidden = !notice;
  label.textContent = notice ?? "";
  label.classList.toggle("bad", bad);
}

// `bad` marks the notice as a problem. `replace` means that "back" does not return to the page before.
async function show(name, notice = null, { bad = false, replace = false } = {}) {
  const mine = ++latestShow;
  const tabs = myPages();
  if (location.hash !== `#${name}`) history[replace ? "replaceState" : "pushState"](null, "", `#${name}`);
  document.title = `${tabs[name][0]} - Loan Portal`;
  tell(notice, bad);
  byId("tabs").replaceChildren(...Object.entries(tabs).filter(([, [, , hidden]]) => !hidden).map(([key, [text]]) =>
    el("button", { type: "button", "aria-current": key === name && "page", onclick: () => show(key) }, text)));
  byId("account").replaceChildren(...(user
    ? [el("span", {}, user.customer_id ?? user.email), el("button", { type: "button", onclick: () => logOut() }, "Log out")]
    : []));
  let content;
  try {
    content = await tabs[name][1]();
  } catch (error) {
    content = [el("p", { class: "problem" }, problemText(error))];
  }
  // A slower earlier page must not replace the one opened after it.
  if (mine !== latestShow) return;
  const page = el("div", { class: "page" }, el("h1", {}, tabs[name][0]), ...content);
  byId("main").replaceChildren(
    ["login", "forgot", "reset"].includes(name) ? el("div", { class: "split" }, welcome(), page) : page);
  window.scrollTo(0, 0); // messages are at the top
}

async function start(notice = null) {
  rules ??= await api("GET", "/rules");
  user = token ? await api("GET", "/me") : null;
  await show(pageInAddress(), notice, { replace: true });
}

window.addEventListener("popstate", () => {
  if (!rules) return;
  byId("confirm").close();
  show(pageInAddress(), null, { replace: true });
});
// Errors that nothing else caught.
for (const kind of ["error", "unhandledrejection"]) window.addEventListener(kind, () => tell(BROKEN, true));

function saveLogin(answer) {
  token = answer.access_token;
  sessionStorage.setItem("token", token);
  sessionStorage.setItem("session", answer.session_id);
}

function forgetLogin(notice = null, bad = false) {
  token = user = null;
  sessionStorage.removeItem("token");
  sessionStorage.removeItem("session");
  show("login", notice, { bad, replace: true });
}

// The server ends the login too, so a copied token is useless afterwards.
async function logOut() {
  let [notice, bad] = ["You are logged out.", false];
  try {
    const { answer } = await send("POST", "/session/logout");
    // 401 means that the login was already over.
    if (!answer.ok && answer.status !== 401) throw new Problem([]);
  } catch {
    notice = "You are logged out here, but the server could not end the login. It ends by itself within an hour.";
    bad = true;
  }
  forgetLogin(notice, bad);
}

async function logIn(name, password, notice = null) {
  const answer = await api("POST", "/login", new URLSearchParams({ username: name, password }));
  saveLogin(answer);
  await start(notice);
}

// --- Nobody logged in --------------------------------------------------------

function welcome() {
  const point = (text) => el("li", {}, icon("tick"), text);
  return el("aside", { class: "welcome" }, el("h2", {}, "Simple loans, clear terms"),
    el("ul", {}, point("Apply online. You usually see the result at once."),
      point("See the amount and the interest before you accept."),
      point(`Take up to ${rules.offer_valid_days} days to decide on an offer.`)));
}

const steps = (current) => el("ol", { class: "steps" }, ...["Your details", "Confirm your email", "Done"].map(
  (text, i) => el("li", { class: i < current && "done", "aria-current": i === current && "step" }, `${i + 1}. ${text}`)));

function loginPage() {
  return [el("div", { class: "card" }, makeForm([
    field("Email or customer ID", "name", { autocomplete: "username", value: newAccount?.customer_id }),
    field("Password", "password", { type: "password", autocomplete: "current-password" }),
  ], [["Log in", (values) => logIn(values.name, values.password)]]),
  el("p", {}, el("button", { type: "button", class: "link", onclick: () => show("forgot") }, "Forgot password?")))];
}

function forgotPage() {
  return [el("div", { class: "card" },
    el("p", {}, "We will email you a code to set a new password."),
    makeForm([field("Your registered email", "email", { type: "email", autocomplete: "email" })], [
      ["Send the code", async (values) => {
        await api("POST", "/forgot-password", values);
        resetEmail = values.email;
        await show("reset", `If this email is registered, a code is on its way. It works for ${rules.code_valid_minutes} minutes.`);
      }],
      ["Back", () => show("login"), true],
    ]))];
}

function resetPage() {
  return [el("div", { class: "card" }, makeForm([
    field("Your registered email", "email", { type: "email", autocomplete: "username", value: resetEmail || null }),
    field("Code from the email", "code", { autocomplete: "one-time-code" }, "Like ABCD-2345"),
    newPasswordField("New password", "new_password"),
    field("Confirm new password", "confirm_password", { type: "password", autocomplete: "new-password" }),
  ], [
    ["Change password", async ({ confirm_password, ...values }) => {
      if (confirm_password !== values.new_password) {
        throw new Problem([{ field: "confirm_password", message: "The two passwords do not match" }]);
      }
      await api("POST", "/reset-password", values);
      resetEmail = "";
      await show("login", "Your password is changed. Please log in.");
    }],
    ["Send a new code", () => show("forgot"), true],
  ]))];
}

const newPasswordField = (label, name, value = null, more = "") => field(label, name,
  { type: "password", minlength: rules.min_password, maxlength: rules.max_password, autocomplete: "new-password", value },
  `At least ${rules.min_password} characters${more}`);

function creditField(year = null, never = false) {
  return fieldOrNone(
    field("Year of your first loan or credit card", "first_credit_year",
      { type: "number", min: 1900, max: todayInIndia().slice(0, 4), value: year }),
    "never_had_credit", "I never had a loan or a credit card", never);
}

function registerPage() {
  const old = newCustomer ?? {}; // filled in again after "Change my details"
  return [steps(0), el("div", { class: "card" }, makeForm([
    group("Contact and login",
      field("Email", "email", { type: "email", autocomplete: "email", value: old.email }, "We will send a code to it"),
      field("Mobile number", "phone", { type: "tel", autocomplete: "tel", value: old.phone }, "10 digits"),
      newPasswordField("Password", "password", old.password)),
    group("About you",
      field("Date of birth", "date_of_birth", { type: "date", max: todayInIndia(), value: old.date_of_birth }, `You must be at least ${rules.min_age}. This can't be changed later.`),
      field("Home", "home_ownership", { options: HOMES, value: old.home_ownership })),
    group("Work and income",
      field("Yearly income", "income", { type: "number", rupees: true, min: 1, step: "0.01", value: old.income }),
      field("Years in a job", "employment_length", { type: "number", min: 0, step: "0.1", value: old.employment_length }, "Write 0 if you don't work")),
    group("Credit history",
      creditField(old.first_credit_year, old.never_had_credit),
      yesOrNo("Have you ever failed to repay a loan?", "defaulted_before", old.defaulted_before)),
  ], [["Continue", async (values) => {
    await api("POST", "/register/code", values);
    newCustomer = values;
    await show("verify", `We sent a code to ${values.email}. It works for ${rules.code_valid_minutes} minutes.`);
  }]]))];
}

function verifyPage() {
  if (!newCustomer) return registerPage();
  return [steps(1), el("div", { class: "card narrow" },
    el("p", {}, `Enter the code we sent to ${newCustomer.email}. Your account is created only after this.`),
    el("p", { class: "hint" }, "No email? Look in your spam folder, or check that the address is right."),
    makeForm([field("Code from the email", "code", { autocomplete: "one-time-code" }, "Like ABCD-2345")], [
      ["Create my account", async (values) => {
        newAccount = await api("POST", "/register", { ...newCustomer, code: values.code });
        newCustomer = null;
        await show("registered");
      }],
      ["Send a new code", async () => {
        await api("POST", "/register/code", newCustomer);
        await show("verify", "A new code is on its way if the last one is more than a minute old.");
      }, true],
      ["Change my details", () => show("register"), true],
    ]))];
}

function registeredPage() {
  if (!newAccount) return loginPage();
  return [steps(2), el("div", { class: "card narrow" },
    el("div", { class: "info" }, el("p", {}, "Your account is ready.")),
    details([["Customer ID", newAccount.customer_id], ["Email", newAccount.email]]),
    el("p", {}, "Please note your customer ID. You can log in with it or with your email."),
    el("button", { type: "button", onclick: () => show("login") }, "Log in"))];
}

// --- Customer ----------------------------------------------------------------

const missingDetails = (profile) =>
  !profile.date_of_birth || (!profile.first_credit_year && !profile.never_had_credit);

async function applyPage() {
  const [profile, loans] = await Promise.all([api("GET", "/me/profile"), api("GET", "/applications")]);
  const message = (text, button, tab) => [el("div", { class: "card narrow" }, el("p", {}, text),
    el("button", { type: "button", onclick: () => show(tab) }, button))];

  const open = loans.find((loan) => ["manual_review", "offered", "accepted", "running"].includes(loan.status));
  if (open?.status === "running") return message("Please repay your current loan first. You can have one loan at a time.", "See my loans", "loans");
  if (open?.status === "offered") return message("You have an offer waiting for your answer.", "See the offer", "loans");
  if (open?.status === "accepted") return message("You already accepted a loan. Receive the money or cancel it first.", "See my loan", "loans");
  if (open) return message("Our team is still checking your last application.", "See my loans", "loans");
  const wait = loans.find((loan) => loan.may_apply_again_at && new Date(loan.may_apply_again_at) > new Date());
  if (wait) return message(`You can apply again on ${day(wait.may_apply_again_at)}.`, "See my loans", "loans");
  if (missingDetails(profile)) return message("Please fill in your missing details first.", "Fill in my details", "details");

  const form = makeForm([
    group("The loan",
      field("Loan amount", "loan_amount", { type: "number", rupees: true, min: 1, step: "0.01" },
        `Usually at most ${rules.loan_limit_percent}% of your yearly income. If you ask for more, we offer less.`),
      field("What is it for?", "loan_intent", { options: PURPOSES }),
      field("Pay back in", "tenure_months", { options: Object.fromEntries(rules.tenures.map((number) => [number, months(number)])) }, "One instalment every month"),
      fieldOrNone(field("CIBIL score", "cibil_score", { type: "number", min: rules.min_cibil, max: rules.max_cibil },
        `${rules.min_cibil} to ${rules.max_cibil}`),
        "no_cibil_score", "I don't have a CIBIL score")),
    group("Are these still correct?",
      field("Yearly income", "income", { type: "number", rupees: true, min: 1, step: "0.01", value: profile.income }),
      field("Years in a job", "employment_length",
        { type: "number", min: 0, step: "0.1", value: profile.employment_length }, "Write 0 if you don't work")),
  ], [["Submit application", async (values) => {
    await api("POST", "/applications", { ...values, tenure_months: Number(values.tenure_months) });
    await show("loans", "Your application is saved. The result is below.");
  }]]);
  return [el("div", { class: "with-side" }, el("div", { class: "card" }, form),
    el("aside", { class: "card side" }, el("h3", {}, "How it works"), el("ul", {},
      el("li", {}, "You usually see the result at once. Our team checks some applications first."),
      el("li", {}, `An offer stays open for ${rules.offer_valid_days} days. You can accept or decline it.`),
      el("li", {}, moneyTime()),
      el("li", {}, "You can have one loan at a time."))))];
}

const moneyReady = (loan) => new Date(loan.money_ready_at) <= new Date();

function loanMessage(loan) {
  if (loan.status === "manual_review") return "We will show the result here. You don't need to do anything.";
  if (loan.status === "offered") {
    const less = loan.offered_amount < loan.requested_amount
      ? `You asked for ${money(loan.requested_amount)}. We can offer ${money(loan.offered_amount)}. ` : "";
    return `${less}Please answer before ${day(loan.offer_ends_at)}.`;
  }
  if (loan.status === "rejected") return `You can apply again on ${day(loan.may_apply_again_at)}.`;
  if (loan.status === "accepted") return moneyReady(loan)
    ? `Your money is ready. Receive it before ${dayAndTime(loan.receive_before)}, or the loan is cancelled. The loan is final once you receive the money.`
    : `We are preparing your money. You can receive it from ${dayAndTime(loan.money_ready_at)}. Changed your mind? You can cancel until you receive it.`;
  if (loan.status === "cancelled") return "This loan ended before the money was received. You owe nothing and can apply again.";
  if (loan.status === "expired") return `The offer was not answered in ${rules.offer_valid_days} days. You can apply again.`;
  return null;
}

function loanCard(loan) {
  let [status, look] = statusOf(loan.status);
  if (loan.status === "accepted") [status, look] = moneyReady(loan) ? ["Money ready", "good"] : ["Preparing your money", "wait"];
  const message = loanMessage(loan);
  const card = el("div", { class: "card" },
    el("div", { class: "card-top" },
      el("h2", {}, `Loan for: ${PURPOSES[loan.loan_intent] ?? loan.loan_intent}`), el("span", { class: `status ${look}` }, status)),
    el("p", { class: "amount" }, money(loan.offered_amount ?? loan.requested_amount)),
    details([
      ["Applied", loan.applied_at ? day(loan.applied_at) : "Old loan, date not known"],
      ["Interest", loan.interest_rate != null ? `${loan.interest_rate}% a year` : null],
      ["Pay back in", loan.tenure_months && months(loan.tenure_months)],
      ["Started", loan.loan_start_date && day(loan.loan_start_date)],
      ["CIBIL score", loan.cibil_score],
    ]),
    message && el("div", { class: "info" }, el("p", {}, message),
      loan.status === "offered" && el("p", {}, moneyTime())));
  if (loan.status === "accepted") card.append(moneyForm(loan));
  if (loan.status !== "offered") return card;

  const answer = async (accept) => {
    const question = accept
      ? `Accept the loan of ${money(loan.offered_amount)} at ${loan.interest_rate}% a year?\n\nYour money is ready in ${rules.money_ready_after_days} days. Until you receive it, you can still cancel.`
      : "Decline this offer? This can't be undone.";
    if (!(await confirmFirst(question, accept ? "Accept the offer" : "Decline the offer"))) return;
    const now = await api("POST", `/applications/${loan.id}/answer`, { accept });
    const notices = { accepted: "You accepted the offer. We are preparing your money.", declined: "You declined the offer.", expired: "Sorry, this offer has expired." };
    await show("loans", notices[now.status], { bad: now.status === "expired" });
  };
  card.append(makeForm([], [["Accept offer", () => answer(true)], ["Decline offer", () => answer(false), true]]));
  return card;
}

// Before the money is ready there is only Cancel.
function moneyForm(loan) {
  const send = async (question, yes, request) => {
    if (!(await confirmFirst(question, yes))) return;
    const now = await request();
    await show("loans", now.status === "running"
      ? `You received ${money(loan.offered_amount)}. Your loan has started.` : "The loan is cancelled. You owe nothing.");
  };
  const receive = [`Receive ${money(loan.offered_amount)}`, () => send(
    `Receive ${money(loan.offered_amount)} at ${loan.interest_rate}% a year?\n\nThe loan starts today and can't be cancelled after this.`,
    "Receive the money", () => api("POST", `/applications/${loan.id}/receive`))];
  const cancel = ["Cancel loan", () => send(
    "Cancel this loan? You will not get the money. You can apply again at any time.",
    "Cancel the loan", () => api("POST", `/applications/${loan.id}/cancel`)), true];
  return makeForm([], moneyReady(loan) ? [receive, cancel] : [cancel]);
}

async function loansPage() {
  const loans = await api("GET", "/applications");
  return loans.length ? cardsOf(loans, loanCard) : [el("div", { class: "card" }, "You have not applied for a loan yet.")];
}

async function detailsPage() {
  const profile = await api("GET", "/me/profile");
  const born = profile.date_of_birth;
  const credit = profile.never_had_credit ? "Never had a loan or card" : profile.first_credit_year;
  // [name, present value, how to make its input]. A row without an input can't be changed.
  const groups = {
    Account: [
      ["Customer ID", profile.customer_id], ["Email", user.email], ["Mobile number", user.phone],
    ],
    Personal: [
      ["Date of birth", born && day(born), born ? null
        : () => field("Date of birth", "date_of_birth", { type: "date", max: todayInIndia() }, "This can't be changed later.")],
      ["Home", HOMES[profile.home_ownership],
        () => field("Home", "home_ownership", { options: HOMES, value: profile.home_ownership })],
    ],
    "Work and credit": [
      ["Yearly income", money(profile.income),
        () => field("Yearly income", "income", { type: "number", rupees: true, min: 1, step: "0.01", value: profile.income })],
      ["Years in a job", profile.employment_length,
        () => field("Years in a job", "employment_length", { type: "number", min: 0, step: "0.1", value: profile.employment_length }, "Write 0 if you don't work")],
      ["First loan or credit card", credit, () => creditField(profile.first_credit_year, profile.never_had_credit)],
    ],
  };

  const save = async (values) => {
    // Only what changed is sent.
    const changes = Object.fromEntries(
      Object.entries(values).filter(([name, value]) => value != null && value !== profile[name]));
    if ("first_credit_year" in changes) delete changes.never_had_credit;
    if (!Object.keys(changes).length) return show("details", "Nothing was changed.");
    await api("PATCH", "/me/profile", changes);
    await show("details", "Your details are saved.");
  };

  const cards = [];
  const rows = [];
  // While one row is open, the others are blurred and can't be used.
  const open = (row, makeInput) => {
    const before = [...row.childNodes];
    const lockOthers = (locked) => {
      for (const card of cards) card.classList.toggle("editing", locked);
      for (const other of rows) other.inert = locked && other !== row;
      row.classList.toggle("open", locked);
    };
    const close = () => {
      lockOthers(false);
      row.replaceChildren(...before);
      row.querySelector("button").focus();
    };
    lockOthers(true);
    row.replaceChildren(makeForm([makeInput()], [["Save", save], ["Cancel", close, true]]));
    row.querySelector("input:not(:disabled), select").focus();
  };
  const makeRow = ([name, value, makeInput]) => {
    const missing = value == null;
    const action = missing ? "Add" : "Edit";
    const row = el("div", { class: "row" }, el("span", { class: "name" }, name),
      el("span", { class: missing ? "value missing" : "value" }, missing ? "Not filled in" : String(value)),
      makeInput
        ? el("button", { type: "button", class: "link", "aria-label": `${action}: ${name}`, onclick: () => open(row, makeInput) },
          icon("pencil"), action)
        : el("span", { class: "locked" }, icon("lock"), "Can't be changed"));
    rows.push(row);
    return row;
  };
  for (const [title, list] of Object.entries(groups)) {
    cards.push(el("section", { class: "card rows" }, el("h3", {}, title), ...list.map(makeRow)));
  }
  return cards;
}

// --- Team --------------------------------------------------------------------

function reviewCard(review) {
  const noScore = review.cibil_score == null;
  const decide = async (values, approve) => {
    const amount = values.amount ?? review.normal_amount;
    const question = approve
      ? `Offer ${money(amount)} to ${review.customer_id}? This can't be undone.`
      : `Reject ${review.customer_id}? They must wait ${rules.wait_after_rejection_days} days. This can't be undone.`;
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
      ["Asked for", `${money(review.requested_amount)} for ${PURPOSES[review.loan_intent]}, ${months(review.tenure_months)}`],
      ["Applied", day(review.applied_at)],
      ["Yearly income", money(review.income)],
      ["CIBIL score", noScore ? "None" : `${review.cibil_score} (rating ${review.internal_credit_rating}, ${review.interest_rate}%)`],
      ["Age", review.age], ["Years in a job", review.employment_length],
      ["Home", HOMES[review.home_ownership]],
      ["Credit history", `${review.credit_history_length} years`],
      ["Past defaults", review.past_defaults],
      ["Model's rough score", `${review.rough_score.toFixed(2)} (the model rejects from ${review.threshold}). Only a guide.`],
    ]),
    makeForm([group("Decision",
      field("Amount to offer", "amount",
        { type: "number", rupees: true, min: 1, max: review.largest_amount, step: "0.01", value: review.normal_amount },
        `Normal: ${money(review.normal_amount)}. At most: ${money(review.largest_amount)}.`),
      noScore ? field("Rating", "rating", {
        options: Object.fromEntries(Object.entries(rules.interest_rates).map(([rating, rate]) => [rating, `${rating} (${rate}%)`])),
        value: rules.review_rating_without_cibil,
      }, "Gives the interest rate") : null),
    ], [
      ["Approve", (values) => decide(values, true)],
      ["Reject", (values) => decide(values, false), true],
    ]));
}

function reviewsPage() {
  return pagedList("/reviews", reviewCard, "No application is waiting.");
}

function openLoanCard(loan) {
  const unpaid = loan.status === "defaulted";
  const today = todayInIndia();
  const form = unpaid
    ? makeForm([group("Record the payment", field("Paid back on", "repaid_on", { type: "date", max: today }))], [["Default was paid back", async (values) => {
      if (!(await confirmFirst(`${loan.customer_id} paid the default back on ${day(values.repaid_on)}? This can't be undone.`, "Yes, save"))) return;
      await api("POST", `/loans/${loan.id}/default-repaid`, values);
      await show("open", `${loan.customer_id}: default paid back. They may apply again.`);
    }]])
    : makeForm([group("Record the result",
      field("What happened?", "outcome", {
        options: { ...OUTCOMES, defaulted: `${OUTCOMES.defaulted} (more than ${rules.default_after_days_late} days late)` },
      }),
      field("On which day?", "outcome_date", { type: "date", min: loan.loan_start_date, max: today },
        `A default is possible from ${day(loan.earliest_default_date)}`)),
    ], [["Save the result", async (values) => {
      if (!(await confirmFirst(`Save "${OUTCOMES[values.outcome]}" for ${loan.customer_id} on ${day(values.outcome_date)}? This can't be undone.`, "Yes, save"))) return;
      await api("POST", `/loans/${loan.id}/outcome`, values);
      await show("open", `${loan.customer_id}: saved as "${OUTCOMES[values.outcome]}".`);
    }]]);
  return el("div", { class: "card" },
    el("div", { class: "card-top" }, el("h2", {}, `${loan.customer_id}: ${money(loan.offered_amount)}`),
      el("span", { class: `status ${statusOf(loan.status)[1]}` }, unpaid ? "Default, not paid back" : "Running")),
    details([["Email", loan.email], ["Mobile number", loan.phone],
      ["Started", day(loan.loan_start_date)], ["Planned end", day(loan.planned_end_date)],
      ["Interest", `${loan.interest_rate}% a year`]]),
    form);
}

function openLoansPage() {
  return pagedList("/loans", openLoanCard, "No loan is running.");
}

// --- Admin -------------------------------------------------------------------

function teamAccountPage() {
  return [el("div", { class: "card narrow" }, makeForm([
    field("Team member's email", "email", { type: "email", autocomplete: "off" }),
    newPasswordField("Password", "password", null, ". Give it to them yourself."),
  ], [["Create team account", async (values) => {
    const account = await api("POST", "/team-accounts", values);
    await show("accounts", `Team account ${account.email} created.`);
  }]]))];
}

function changeAccountPage() {
  const change = (question, changes, done) => async (values) => {
    if (!(await confirmFirst(`${question} ${values.account}?`, "Yes"))) return;
    const account = await api("PATCH", "/accounts", { ...values, ...changes });
    await show("access", `${account.customer_id ?? account.email} ${done}.`);
  };
  return [el("div", { class: "card narrow" },
    el("p", {}, "This works at once and ends the logins of this account. Only team members and admins have a role that can be changed."),
    makeForm([field("Email or customer ID", "account", { autocomplete: "off" })], [
      ["Switch off", change("Switch off the account of", { active: false }, "can no longer log in")],
      ["Switch on", change("Switch on the account of", { active: true }, "can log in again")],
      ["Make admin", change("Give all admin rights to", { role: "admin" }, "is an admin now")],
      ["Make team member", change("Make a normal team member of", { role: "team" }, "is a team member now")],
    ]))];
}

function correctEmailPage() {
  return [el("div", { class: "card narrow" },
    el("p", {}, "Use this when a customer's email is wrong. First make sure who is asking: whoever owns the new email can set a new password."),
    makeForm([
      field("Customer ID or present email", "account", { autocomplete: "off" }),
      field("Correct email", "new_email", { type: "email", autocomplete: "off" }),
    ], [["Change the email", async (values) => {
      if (!(await confirmFirst(`Change the email of ${values.account} to ${values.new_email}?`, "Yes, change it"))) return;
      const account = await api("POST", "/email-corrections", values);
      await show("emails", `${account.customer_id} now has the email ${account.email}.`);
    }]]))];
}

function historyCard(entry) {
  return el("div", { class: "card" }, el("div", { class: "card-top" },
    el("h2", {}, entry.action[0].toUpperCase() + entry.action.slice(1)), el("span", { class: "hint" }, dayAndTime(entry.happened_at))),
  details([["For", entry.subject], ["Done by", entry.who ?? "Script on the server"], ["Details", entry.details]]));
}

function historyPage() {
  return pagedList("/history", historyCard, "Nothing was changed yet.");
}

start().catch((error) => {
  if (rules && !token) return; // the login is over, and forgetLogin already shows the login page
  byId("main").replaceChildren(el("div", { class: "card narrow" }, el("p", { class: "problem", role: "alert" }, problemText(error)),
    el("button", { type: "button", onclick: () => location.reload() }, "Try again")));
});
