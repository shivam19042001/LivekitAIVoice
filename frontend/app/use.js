"use client";
import { useCallback, useEffect, useState } from "react";
import { api } from "./api";

// Load a path, optionally again every `every` seconds.
export function useApi(path, every) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    try {
      setData(await api(path));
      setError("");
    } catch (e) {
      setError(e.message);
    }
  }, [path]);
  useEffect(() => {
    load();
    if (!every) return;
    const timer = setInterval(load, every * 1000);
    return () => clearInterval(timer);
  }, [load, every]);
  return { data, error, load };
}

export async function attempt(action) {
  try {
    await action();
    return true;
  } catch (e) {
    alert(e.message);
    return false;
  }
}
