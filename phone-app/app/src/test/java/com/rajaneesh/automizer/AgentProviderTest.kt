package com.rajaneesh.automizer

import org.junit.Assert.assertEquals
import org.junit.Test

class AgentProviderTest {
    private fun agent(name: String, provider: String) = Agent(
        name = name, status = "available", activity = "", provider = provider, profile = "",
        limited = false, resetAt = "", resetPassed = false, chatState = "quiet",
        openChat = false, openChatCount = 0, model = "", plan = "",
    )

    @Test
    fun recognisesGeminiByAccountSuffixAndProviderMetadata() {
        assertEquals("gemini", agentProvider(agent("Rajaneesh9926-Gemini", "")))
        assertEquals("gemini", agentProvider(agent("GeminiWorker", "Google Gemini")))
    }

    @Test
    fun existingProviderClassificationRemainsUnchanged() {
        assertEquals("chatgpt", agentProvider(agent("Rajaneesh2-ChatGPT", "openai")))
        assertEquals("claude", agentProvider(agent("Rajaneesh2-Claude", "anthropic")))
    }
}
