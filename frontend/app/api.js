const BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
const KEY = "hedonfit-password";

export const password = {
  get: () => sessionStorage.getItem(KEY) || "",
  set: (value) => sessionStorage.setItem(KEY, value),
  clear: () => sessionStorage.removeItem(KEY),
};

async function send(path, method = "GET", body) {
  let res;
  try {
    res = await fetch(BASE + path, {
      method,
      headers: { "X-Dashboard-Password": password.get(), "Content-Type": "application/json" },
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new Error("Cannot reach the backend at " + BASE);
  }
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(typeof data.detail === "string" ? data.detail : "Request failed (" + res.status + ")");
  }
  return res;
}

export const api = async (path, method, body) => (await send(path, method, body)).json();

// The audio tag cannot send the password header, so fetch the file first.
export const audioUrl = async (path) => URL.createObjectURL(await (await send(path)).blob());
