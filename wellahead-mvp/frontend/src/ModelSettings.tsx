import type { ModelCapabilities } from './types'

export default function ModelSettings({ capabilities, consent, onChange }: {
  capabilities?: ModelCapabilities
  consent: boolean
  onChange: (value: boolean) => void
}) {
  const local = capabilities?.model_backend === 'ollama' || capabilities?.model_location === 'local'
  const external = capabilities?.model_backend === 'openai' || capabilities?.model_backend === 'gemini' || capabilities?.model_location === 'external'
  const testModel = capabilities?.test_model === true
  const externalProvider = capabilities?.model_backend === 'gemini' ? 'Google Gemini' : capabilities?.model_backend === 'openai' ? 'OpenAI' : 'External provider'
  return <section aria-labelledby="model-processing-heading">
    <h2 id="model-processing-heading">{testModel ? 'Test model processing' : local ? 'Local model processing' : external ? 'External model processing' : 'Optional model processing'}</h2>
    {testModel ? <p>Scripted test model (no network calls). This test-only adapter exercises the interface; it does not demonstrate real LLM decision making.</p> : local ? <>
      <p>Optional model calls send minimized activity aggregates and structured context only to local Ollama on this computer. These summaries are sensitive. They are not sent to a cloud model provider. Raw histories, credentials, names, and account identifiers are excluded.</p>
      <p className="model-configuration"><strong>Local model:</strong> {capabilities?.model_name || 'Qwen2.5-7b'} · Ollama</p>
    </> : external ? <>
      <p>Optional model calls send minimized activity aggregates and structured context to an external provider. These summaries are sensitive, not anonymous. Raw histories, credentials, names, and account identifiers are excluded.</p>
      {capabilities?.model_name && <p className="model-configuration"><strong>External model:</strong> {capabilities.model_name} · {externalProvider}</p>}
    </> : <p>No model is configured, so activity questions and plan offers are paused. You can still inspect recorded history and saved evidence. You can update consent here before a model is configured.</p>}
    {local && !capabilities?.model_configured && <p className="field-help">The local model is not ready. Check that Ollama is running and the configured model is available. Recorded history and saved evidence remain available.</p>}
    <label className="checkbox-row"><input type="checkbox" checked={consent} onChange={event => onChange(event.target.checked)}/>{testModel ? 'Allow the scripted test model to make review decisions' : local ? 'Use the local Qwen model' : external ? 'I consent to external model processing of these minimized summaries.' : 'Allow the configured model to process minimized summaries.'}</label>
    <p className="field-help">{testModel ? 'This automated-test choice does not grant consent for a real model provider.' : local ? 'Local model processing requires your opt-in. With processing off, you can inspect records; adaptive questions and plan offers are paused.' : external ? 'You can inspect records without sharing. Adaptive questions and plan offers require your consent to model processing.' : 'Consent does not enable an unavailable model.'} A model cannot approve your plan.</p>
    <p className="field-help">For repeatability, model requests use temperature 0 and saved decisions can be reused for unchanged inputs. A new model run can still produce a different valid decision.</p>
  </section>
}
