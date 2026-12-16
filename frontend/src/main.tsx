import { QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { ApiError } from "./api/client";
import Tutorial from "./components/Tutorial";
import { switchUser } from "./hooks/session";
import "./index.css";

const queryClient: QueryClient = new QueryClient({
  // A session that ended elsewhere (password reset, account deleted) goes back to the sign-in screen.
  queryCache: new QueryCache({
    onError: (err) => {
      if (err instanceof ApiError && err.status === 401) switchUser(queryClient, null);
    },
  }),
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      refetchOnWindowFocus: false,
      retry: (count, err) => !(err instanceof ApiError && err.status < 500) && count < 2,
    },
  },
});

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <App />
        <Tutorial />
      </BrowserRouter>
    </QueryClientProvider>
  </React.StrictMode>,
);
