import { Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import { StoreProvider } from "./lib/store";
import Analysis from "./pages/Analysis";
import Compare from "./pages/Compare";
import JobDetail from "./pages/JobDetail";
import Launch from "./pages/Launch";
import Leaderboard from "./pages/Leaderboard";
import Monitor from "./pages/Monitor";
import RunDetail from "./pages/RunDetail";
import Runs from "./pages/Runs";
import { Empty } from "./components/ui";

export default function App() {
  return (
    <StoreProvider>
      <Layout>
        <Routes>
          <Route path="/" element={<Leaderboard />} />
          <Route path="/runs" element={<Runs />} />
          <Route path="/runs/*" element={<RunDetail />} />
          <Route path="/compare" element={<Compare />} />
          <Route path="/analysis" element={<Analysis />} />
          <Route path="/launch" element={<Launch />} />
          <Route path="/monitor" element={<Monitor />} />
          <Route path="/jobs/:id" element={<JobDetail />} />
          <Route path="*" element={<Empty title="Page not found">That page does not exist.</Empty>} />
        </Routes>
      </Layout>
    </StoreProvider>
  );
}
