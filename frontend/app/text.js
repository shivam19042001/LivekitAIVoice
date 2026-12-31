export const STATUS = {
  booked: "Booked", confirmed: "Confirmed", visited: "Visited", cancelled: "Cancelled",
  no_show: "No-show", pending: "Pending confirmation", needs_followup: "Needs follow-up",
};

export const REMINDER = {
  set: "Reminder set", requested: "Reminder requested", done: "Reminder done",
  missed: "Reminder missed", not_possible: "Reminder not possible", unknown: "Reminder status unknown",
};

export const CALL_TYPE = { inbound: "inbound", outbound: "outbound", browser: "browser test" };

export const preview = (text, n = 25) => (!text ? "" : text.length > n ? text.slice(0, n) + "…" : text);

export const rupees = (n) => "₹" + Number(n).toLocaleString("en-IN");

export const when = (iso) =>
  new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "short" });

export const length = (s) => Math.floor(s / 60) + "m " + (s % 60) + "s";
