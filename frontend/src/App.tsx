import React from 'react';
import StoryStudio from './pages/StoryStudio';
import { Routes, Route, Navigate } from 'react-router-dom';
import Layout from './components/Layout';
import Accounts from './pages/Accounts';
import Pipelines from './pages/Pipelines';
import Dashboard from './pages/Dashboard';
import Settings from './pages/Settings';
import GenerateStory from './pages/GenerateStory';
import TextStory from './pages/TextStory';
import PatternLibrary from './pages/PatternLibrary';
import WordPressPublisher from './pages/WordPressPublisher';
import ModelBenchmark from './pages/ModelBenchmark';

const App: React.FC = () => {
  return (
    <Layout>
      <Routes>
        <Route path="/" element={<Navigate to="/dashboard" replace />} />
        <Route path="/dashboard" element={<Dashboard />} />
        <Route path="/accounts" element={<Accounts />} />
        <Route path="/pipelines" element={<Pipelines />} />
        <Route path="/settings" element={<Settings />} />
        <Route path="/rewrite" element={<Navigate to="/dashboard" replace />} />
        <Route path="/story-studio" element={<StoryStudio />} />
        <Route path="/generate-story" element={<GenerateStory />} />
        <Route path="/text-story" element={<TextStory />} />
        <Route path="/model-benchmark" element={<ModelBenchmark />} />
        <Route path="/pattern-library" element={<PatternLibrary />} />
        <Route path="/pipeline-workflow" element={<Navigate to="/dashboard?input=v3" replace />} />
        <Route path="/wordpress-publisher" element={<WordPressPublisher />} />
        <Route path="*" element={<div>Page not found</div>} />
      </Routes>
    </Layout>
  );
}

export default App;
