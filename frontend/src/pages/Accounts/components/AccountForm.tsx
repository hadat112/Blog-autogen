import { CheckCircle, RefreshCw, Search, X, XCircle } from "lucide-react";
import React, { useEffect, useState } from "react";
import { getAIModels, testAccount } from "../../../api/client";
import { Account, AccountConfig, AIModel } from "../../../api/types";
import { Button } from "../../../components/ui/Button";
import {
  Card,
  CardContent,
  CardFooter,
  CardHeader,
  CardTitle,
} from "../../../components/ui/Card";
import { Input } from "../../../components/ui/Input";
import { Select } from "../../../components/ui/Select";
import { cn } from "../../../lib/utils";

interface AccountFormProps {
  account: Account | null;
  onClose: () => void;
  onSave: (formData: Partial<Account>) => void;
}

const DEFAULT_AI_BASE_URL = "http://localhost:20128/v1";

const AccountForm: React.FC<AccountFormProps> = ({
  account,
  onClose,
  onSave,
}) => {
  const [formData, setFormData] = useState<Partial<Account>>({
    name: "",
    type: "wp",
    config: {},
  });
  const [testing, setTesting] = useState(false);
  const [loadingModels, setLoadingModels] = useState(false);
  const [modelOptions, setModelOptions] = useState<AIModel[]>([]);
  const [modelFetchError, setModelFetchError] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<{
    success: boolean;
    message: string;
  } | null>(null);

  useEffect(() => {
    if (account) {
      setFormData({
        ...account,
        config: account.type === "ai"
          ? {
              ...(account.config || {}),
              base_url: account.config?.base_url || DEFAULT_AI_BASE_URL,
            }
          : account.config,
      });
    }
  }, [account]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onSave(formData);
  };

  const handleTest = async () => {
    setTesting(true);
    setTestResult(null);
    try {
      const testData = {
        type: formData.type,
        config: formData.config as AccountConfig,
      };
      await testAccount(testData);
      setTestResult({
        success: true,
        message: "Connection verified successfully!",
      });
    } catch (error: any) {
      setTestResult({
        success: false,
        message: error.response?.data?.detail || "Connection test failed.",
      });
    } finally {
      setTesting(false);
    }
  };

  const handleConfigChange = (key: keyof AccountConfig, value: string | number) => {
    setFormData({
      ...formData,
      config: {
        ...(formData.config || {}),
        [key]: value,
      },
    });
  };

  const fetchModels = async () => {
    const baseUrl = (formData.config?.base_url || "").trim();
    if (!baseUrl) {
      setModelFetchError("Enter Base URL first.");
      return;
    }

    setLoadingModels(true);
    setModelFetchError(null);
    try {
      const { data } = await getAIModels({
        base_url: baseUrl,
        api_key: formData.config?.api_key,
      });
      setModelOptions(data);
      if (data.length === 0) {
        setModelFetchError("No models returned from this endpoint.");
      }
    } catch (error: any) {
      setModelFetchError(
        error.response?.data?.detail || error.message || "Failed to fetch models.",
      );
    } finally {
      setLoadingModels(false);
    }
  };

  const modelLabel = (model: AIModel) => {
    const name = model.name && model.name !== model.id ? `${model.name} - ` : "";
    const context = model.context_length
      ? ` (${model.context_length.toLocaleString()} ctx)`
      : "";
    return `${name}${model.id}${context}`;
  };

  const renderModelField = (
    label: string,
    key: "text_model" | "fallback_text_model" | "image_model",
    fallback: string,
    required = true,
  ) => (
    <div className="space-y-1">
      <label className="text-sm font-medium text-content-primary">
        {label}
      </label>
      <div className="flex space-x-2">
        {modelOptions.length > 0 ? (
          <Select
            className="flex-1"
            value={formData.config?.[key] || fallback}
            onChange={(e) => handleConfigChange(key, e.target.value)}
          >
            {!required && <option value="">-- No fallback --</option>}
            {modelOptions.map((model) => (
              <option key={model.id} value={model.id}>
                {modelLabel(model)}
              </option>
            ))}
          </Select>
        ) : (
          <Input
            type="text"
            required={required}
            className="flex-1"
            value={formData.config?.[key] || fallback}
            onChange={(e) => handleConfigChange(key, e.target.value)}
          />
        )}
        <Button
          type="button"
          variant="outline"
          size="icon"
          onClick={fetchModels}
          disabled={loadingModels}
          title="Fetch models from Base URL"
        >
          {loadingModels ? (
            <RefreshCw size={16} className="animate-spin" />
          ) : (
            <Search size={16} />
          )}
        </Button>
      </div>
    </div>
  );

  const renderConfigFields = () => {
    switch (formData.type) {
      case "wp":
        return (
          <>
            <div className="space-y-1">
              <label className="text-sm font-medium text-content-primary">
                WordPress URL
              </label>
              <Input
                type="url"
                required
                value={formData.config?.url || ""}
                onChange={(e) => handleConfigChange("url", e.target.value)}
                placeholder="https://yourblog.com"
              />
            </div>
            <div className="space-y-1">
              <label className="text-sm font-medium text-content-primary">
                Username
              </label>
              <Input
                type="text"
                required
                value={formData.config?.username || ""}
                onChange={(e) => handleConfigChange("username", e.target.value)}
              />
            </div>
            <div className="space-y-1">
              <label className="text-sm font-medium text-content-primary">
                Application Password
              </label>
              <Input
                type="password"
                required
                value={formData.config?.password || ""}
                onChange={(e) => handleConfigChange("password", e.target.value)}
              />
            </div>
          </>
        );
      case "ai":
        return (
          <>
            <div className="space-y-1">
              <label className="text-sm font-medium text-content-primary">
                AI Provider API Key
              </label>
              <Input
                type="password"
                required
                value={formData.config?.api_key || ""}
                onChange={(e) => handleConfigChange("api_key", e.target.value)}
              />
            </div>
            <div className="space-y-1">
              <label className="text-sm font-medium text-content-primary">
                Base URL
              </label>
              <Input
                type="url"
                required
                value={formData.config?.base_url || DEFAULT_AI_BASE_URL}
                onChange={(e) => handleConfigChange("base_url", e.target.value)}
              />
              {modelFetchError && (
                <p className="text-xs text-status-danger">{modelFetchError}</p>
              )}
              {modelOptions.length > 0 && (
                <p className="text-xs text-content-secondary">
                  Loaded {modelOptions.length} models.
                </p>
              )}
            </div>
            <div>
              <label className="mb-1 block text-sm font-medium">Maximum concurrent AI requests</label>
              <input aria-label="Maximum concurrent AI requests" type="number" min={1} max={8}
                className="w-full rounded-md border p-2"
                value={formData.config?.max_concurrency ?? 2}
                onChange={(e) => handleConfigChange("max_concurrency", Number(e.target.value))} />
              <p className="mt-1 text-xs">Each new article translates one chunk at a time. This limit is shared across articles and other AI requests using the same credentials.</p>
            </div>
            <div>
              <label htmlFor="ai-request-characters" className="mb-1 block text-sm font-medium">Maximum source characters per request</label>
              <Input id="ai-request-characters" type="number" min={1000} max={50000} step={1}
                placeholder="Use global setting"
                value={formData.config?.translation_chunk_size ?? ""}
                onChange={(event) => handleConfigChange("translation_chunk_size", event.target.value === "" ? "" : Number(event.target.value))} />
              <p className="mt-1 text-xs text-content-secondary">Optional: 1,000–50,000 source characters. Leave blank to use Settings. Existing retries keep their saved chunk size.</p>
            </div>
            {renderModelField("Text Model", "text_model", "gpt-4o")}
            {renderModelField("Fallback Text Model", "fallback_text_model", "", false)}
            {renderModelField("Image Model", "image_model", "dall-e-3")}
          </>
        );
      case "fb":
        return (
          <>
            <div className="space-y-1">
              <label className="text-sm font-medium text-content-primary">
                Page ID
              </label>
              <Input
                type="text"
                required
                value={formData.config?.page_id || ""}
                onChange={(e) => handleConfigChange("page_id", e.target.value)}
              />
            </div>
            <div className="space-y-1">
              <label className="text-sm font-medium text-content-primary">
                Access Token
              </label>
              <Input
                type="password"
                required
                value={formData.config?.access_token || ""}
                onChange={(e) =>
                  handleConfigChange("access_token", e.target.value)
                }
              />
            </div>
          </>
        );
      case "tg":
        return (
          <>
            <div className="space-y-1">
              <label className="text-sm font-medium text-content-primary">
                Bot Token
              </label>
              <Input
                type="password"
                required
                value={formData.config?.bot_token || ""}
                onChange={(e) =>
                  handleConfigChange("bot_token", e.target.value)
                }
              />
            </div>
            <div className="space-y-1">
              <label className="text-sm font-medium text-content-primary">
                Chat ID
              </label>
              <Input
                type="text"
                required
                value={formData.config?.chat_id || ""}
                onChange={(e) => handleConfigChange("chat_id", e.target.value)}
              />
            </div>
          </>
        );
      default:
        return (
          <p className="text-sm text-content-secondary">
            Select an account type to configure
          </p>
        );
    }
  };

  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4">
      <Card className="flex max-h-[calc(100dvh-2rem)] w-full max-w-md flex-col overflow-hidden shadow-xl border-none">
        <CardHeader className="flex shrink-0 flex-row justify-between items-center border-b border-border-subtle p-6">
          <CardTitle className="text-xl">
            {account ? "Edit Account" : "Add New Account"}
          </CardTitle>
          <Button
            variant="ghost"
            size="icon"
            onClick={onClose}
            className="text-content-tertiary"
          >
            <X size={24} />
          </Button>
        </CardHeader>

        <form onSubmit={handleSubmit} className="flex min-h-0 flex-1 flex-col overflow-hidden">
          <CardContent className="min-h-0 flex-1 space-y-4 overflow-y-auto overscroll-contain p-6">
            <div className="space-y-1">
              <label className="text-sm font-medium text-content-primary">
                Account Name
              </label>
              <Input
                type="text"
                required
                value={formData.name}
                onChange={(e) =>
                  setFormData({ ...formData, name: e.target.value })
                }
                placeholder="e.g. My WordPress Blog"
              />
            </div>

            <div className="space-y-1">
              <label className="text-sm font-medium text-content-primary">
                Service Type
              </label>
              <Select
                value={formData.type}
                onChange={(e) =>
                  setFormData({
                    ...formData,
                    type: e.target.value as any,
                    config: e.target.value === "ai"
                      ? { base_url: DEFAULT_AI_BASE_URL }
                      : {},
                  })
                }
              >
                <option value="wp">WordPress</option>
                <option value="fb">Facebook Page</option>
                <option value="ai">AI Provider</option>
                <option value="tg">Telegram</option>
              </Select>
            </div>

            <div className="pt-4 border-t border-border-subtle space-y-4">
              {renderConfigFields()}
            </div>
          </CardContent>

          <CardFooter className="shrink-0 p-6 border-t border-border-subtle flex flex-col space-y-3">
            {testResult && (
              <div
                className={`w-full p-3 rounded-lg text-sm flex items-start space-x-2 ${
                  testResult.success
                    ? "bg-status-success/10 text-status-success border border-status-success/20"
                    : "bg-status-danger/10 text-status-danger border border-status-danger/20"
                }`}
              >
                {testResult.success ? (
                  <CheckCircle size={18} className="mt-0.5" />
                ) : (
                  <XCircle size={18} className="mt-0.5" />
                )}
                <span>{testResult.message}</span>
              </div>
            )}

            <div className="flex flex-wrap justify-between items-center gap-3 w-full pt-2">
              <Button
                type="button"
                variant="ghost"
                onClick={handleTest}
                disabled={testing}
                className="text-accent hover:bg-canvas"
              >
                <RefreshCw
                  size={18}
                  className={cn("mr-2", testing && "animate-spin")}
                />
                Test Connection
              </Button>

              <div className="flex space-x-3">
                <Button variant="ghost" type="button" onClick={onClose}>
                  Cancel
                </Button>
                <Button type="submit">{account ? "Update" : "Create"}</Button>
              </div>
            </div>
          </CardFooter>
        </form>
      </Card>
    </div>
  );
};

export default AccountForm;
