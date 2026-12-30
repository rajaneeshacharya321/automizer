package com.rajaneesh.automizer

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class AgentWatchStateTest {
    private fun agent(
        chatState: String,
        openChat: Boolean = true,
        limited: Boolean = false,
        status: String = "available",
        resetAt: String = "",
        nearLimit: Boolean = false,
    ) = Agent(
        name = "Rajaneesh72-ChatGPT",
        status = status,
        activity = "",
        provider = "openai",
        profile = "",
        limited = limited,
        resetAt = resetAt,
        resetPassed = false,
        chatState = chatState,
        openChat = openChat,
        openChatCount = if (openChat) 1 else 0,
        model = "",
        plan = "",
        nearLimit = nearLimit,
    )

    @Test
    fun approvalIsDistinctFromFreeAndReplying() {
        val approval = agent(chatState = "approval")
        assertEquals("Approval needed", agentState(approval))
        assertEquals("Waiting for approval · In chat", agentDetail(approval))
        assertEquals("Working", agentState(agent(chatState = "replying")))
        assertEquals("Free", agentState(agent(chatState = "quiet")))
    }

    @Test
    fun approvalRemainsVisibleWithoutOpenChatFlag() {
        val approval = agent(chatState = "approval", openChat = false)
        assertEquals("Approval needed", agentState(approval))
        assertEquals("Waiting for approval", agentDetail(approval))
    }

    @Test
    fun confirmedLimitTakesPrecedenceAndKeepsResetTime() {
        val limited = agent(
            chatState = "approval",
            limited = true,
            status = "limited",
            resetAt = "2026-12-30T19:15",
        )
        assertEquals("Limit reached", agentState(limited))
        assertTrue(agentDetail(limited).startsWith("Resets "))
    }

    @Test
    fun approvalTakesPrecedenceOverNearLimit() {
        val approval = agent(chatState = "approval", nearLimit = true)
        assertEquals("Approval needed", agentState(approval))
        assertTrue(agentDetail(approval).startsWith("Waiting for approval"))
    }
}
