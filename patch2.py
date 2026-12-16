import pathlib

CALC = r'''package com.example.llama

object Calc {

    private class P(val s: String) {
        var i = 0

        fun peek(): Char = if (i < s.length) s[i] else '\u0000'

        fun ws() {
            while (i < s.length && s[i] == ' ') i++
        }

        fun expr(): Double {
            var v = term()
            while (true) {
                ws()
                val c = peek()
                if (c == '+') { i++; v += term() }
                else if (c == '-') { i++; v -= term() }
                else return v
            }
        }

        fun term(): Double {
            var v = unary()
            while (true) {
                ws()
                val c = peek()
                if (c == '*') { i++; v *= unary() }
                else if (c == '/') { i++; v /= unary() }
                else return v
            }
        }

        fun unary(): Double {
            ws()
            val c = peek()
            if (c == '-') { i++; return -unary() }
            if (c == '+') { i++; return unary() }
            return power()
        }

        fun power(): Double {
            val base = atom()
            ws()
            if (peek() == '^') {
                i++
                return Math.pow(base, unary())
            }
            return base
        }

        fun atom(): Double {
            ws()
            if (peek() == '(') {
                i++
                val v = expr()
                ws()
                if (peek() != ')') throw IllegalArgumentException("нет закрывающей скобки")
                i++
                return v
            }
            if (s.startsWith("sqrt", i)) {
                i += 4
                ws()
                if (peek() != '(') throw IllegalArgumentException("после sqrt нужна скобка")
                i++
                val v = expr()
                ws()
                if (peek() != ')') throw IllegalArgumentException("нет закрывающей скобки")
                i++
                return Math.sqrt(v)
            }
            val st = i
            while (i < s.length && (s[i].isDigit() || s[i] == '.')) i++
            if (st == i) throw IllegalArgumentException("не понял выражение")
            return s.substring(st, i).toDouble()
        }
    }

    private fun normalize(raw: String): String {
        return raw
            .replace('\u2212', '-')
            .replace('\u2013', '-')
            .replace('\u00D7', '*')
            .replace('\u00B7', '*')
            .replace('\u2219', '*')
            .replace('\u00F7', '/')
            .replace(':', '/')
            .replace(',', '.')
            .replace("\u00B2", "^2")
            .replace("\u00B3", "^3")
            .replace('\u00A0', ' ')
            .trim()
    }

    fun format(v: Double): String {
        if (v == Math.rint(v) && Math.abs(v) < 1e15) return v.toLong().toString()
        val t = String.format(java.util.Locale.US, "%.8f", v).trimEnd('0').trimEnd('.')
        return t.replace('.', ',')
    }

    fun eval(raw: String): String? {
        return try {
            val s = normalize(raw)
            if (s.isEmpty()) return null
            val p = P(s)
            val v = p.expr()
            p.ws()
            if (p.i != s.length) return null
            if (v.isNaN() || v.isInfinite()) return null
            format(v)
        } catch (e: Exception) {
            null
        }
    }
}
'''

NEW_FUNS = r'''    private fun handleUserInput() {
        val userMsg = userInputEt.text.toString().trim()
        if (userMsg.isEmpty()) {
            Toast.makeText(this, "Сообщение пустое", Toast.LENGTH_SHORT).show()
            return
        }
        userInputEt.text = null
        messages.add(Message(UUID.randomUUID().toString(), userMsg, true))

        if (userMsg.startsWith("=")) {
            val r = Calc.eval(userMsg.substring(1))
            val answer = if (r != null) "Калькулятор: " + r else "Калькулятор: не понял выражение"
            messages.add(Message(UUID.randomUUID().toString(), answer, false))
            messageAdapter.notifyDataSetChanged()
            messagesRv.scrollToPosition(messages.size - 1)
            return
        }

        generate(userMsg, 0)
    }

    private fun generate(prompt: String, depth: Int) {
        userInputEt.isEnabled = false
        userActionFab.isEnabled = false
        lastAssistantMsg.clear()
        messages.add(Message(UUID.randomUUID().toString(), "", false))
        messageAdapter.notifyDataSetChanged()
        messagesRv.scrollToPosition(messages.size - 1)

        generationJob = lifecycleScope.launch(Dispatchers.Default) {
            var completed = false
            try {
                engine.sendUserPrompt(prompt).collect { token ->
                    withContext(Dispatchers.Main) {
                        val messageCount = messages.size
                        check(messageCount > 0 && !messages[messageCount - 1].isUser)

                        messages.removeAt(messageCount - 1).copy(
                            content = lastAssistantMsg.append(token).toString()
                        ).let { messages.add(it) }

                        messageAdapter.notifyItemChanged(messages.size - 1)
                        messagesRv.scrollToPosition(messages.size - 1)
                    }
                }
                completed = true
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (e: Exception) {
                Log.e(TAG, "Generation failed", e)
            } finally {
                withContext(NonCancellable + Dispatchers.Main) {
                    finishGeneration(completed, depth)
                }
            }
        }
    }

    private fun finishGeneration(completed: Boolean, depth: Int) {
        val text = lastAssistantMsg.toString()
        if (completed && depth < MAX_TOOL_DEPTH) {
            val calls = CALC_REGEX.findAll(text).map { it.groupValues[1].trim() }.toList()
            if (calls.isNotEmpty()) {
                val lines = calls.map { e ->
                    val r = Calc.eval(e)
                    if (r != null) e + " = " + r else e + " = ошибка, проверь запись"
                }
                val joined = lines.joinToString("\n")
                messages.add(Message(UUID.randomUUID().toString(), "Калькулятор:\n" + joined, false))
                messageAdapter.notifyDataSetChanged()
                generate(
                    "Результат калькулятора:\n" + joined +
                        "\nИспользуй именно эти результаты и допиши решение до конца.",
                    depth + 1
                )
                return
            }
        }
        userInputEt.isEnabled = true
        userActionFab.isEnabled = true
    }

'''

root = pathlib.Path("llama.cpp/examples/llama.android/app/src/main/java/com/example/llama")
(root / "Calc.kt").write_text(CALC, encoding="utf-8")

p = root / "MainActivity.kt"
s = p.read_text(encoding="utf-8")
a = s.index("    private fun handleUserInput() {")
b = s.index("    private fun ensureModelsDirectory()")
s = s[:a] + NEW_FUNS + s[b:]
s = s.replace("import kotlinx.coroutines.Job\n", "import kotlinx.coroutines.Job\nimport kotlinx.coroutines.NonCancellable\n")
s = s.replace(
    "        private const val MAX_TEXT_CHARS = 6000\n",
    "        private const val MAX_TEXT_CHARS = 6000\n"
    "        private const val MAX_TOOL_DEPTH = 3\n"
    "        private val CALC_REGEX = Regex(\"\\\\[\\\\[calc:([^\\\\]]*)\\\\]\\\\]\", RegexOption.IGNORE_CASE)\n"
)
p.write_text(s, encoding="utf-8")
print("Calculator patched")
