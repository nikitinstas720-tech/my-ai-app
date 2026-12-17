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

STORE = r'''package com.example.llama

import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.UUID

const val DEFAULT_TITLE = "Новый чат"

data class ChatMeta(val id: String, val title: String, val updated: Long)

class ChatStore(private val dir: File) {

    class Chat(
        val id: String,
        var title: String,
        var sysName: String,
        var sysText: String,
        val msgs: MutableList<Pair<Boolean, String>>,
        var updated: Long
    )

    init {
        if (!dir.exists()) dir.mkdirs()
    }

    fun newChat(sysName: String, sysText: String): Chat {
        return Chat(
            UUID.randomUUID().toString(), DEFAULT_TITLE, sysName, sysText,
            mutableListOf(), System.currentTimeMillis()
        )
    }

    fun save(c: Chat) {
        c.updated = System.currentTimeMillis()
        val o = JSONObject()
        o.put("id", c.id)
        o.put("title", c.title)
        o.put("sysName", c.sysName)
        o.put("sysText", c.sysText)
        o.put("updated", c.updated)
        val arr = JSONArray()
        for ((u, t) in c.msgs) {
            val m = JSONObject()
            m.put("u", u)
            m.put("c", t)
            arr.put(m)
        }
        o.put("msgs", arr)
        File(dir, c.id + ".json").writeText(o.toString(), Charsets.UTF_8)
    }

    fun load(id: String): Chat? {
        return try {
            val f = File(dir, id + ".json")
            if (!f.exists()) return null
            val o = JSONObject(f.readText(Charsets.UTF_8))
            val msgs = mutableListOf<Pair<Boolean, String>>()
            val arr = o.optJSONArray("msgs")
            if (arr != null) {
                for (i in 0 until arr.length()) {
                    val m = arr.getJSONObject(i)
                    msgs.add(Pair(m.optBoolean("u"), m.optString("c")))
                }
            }
            Chat(
                o.optString("id", id), o.optString("title", DEFAULT_TITLE),
                o.optString("sysName"), o.optString("sysText"), msgs, o.optLong("updated")
            )
        } catch (e: Exception) {
            null
        }
    }

    fun list(): List<ChatMeta> {
        val files = dir.listFiles() ?: return emptyList()
        val out = ArrayList<ChatMeta>()
        for (f in files) {
            if (!f.name.endsWith(".json")) continue
            val c = load(f.name.removeSuffix(".json")) ?: continue
            if (c.msgs.isEmpty()) continue
            out.add(ChatMeta(c.id, c.title, c.updated))
        }
        out.sortByDescending { it.updated }
        return out
    }

    fun delete(id: String) {
        File(dir, id + ".json").delete()
    }
}
'''

WEB = r'''package com.example.llama

import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

object WebSearch {

    /** Ищет в Википедии и возвращает пары (название статьи, начало статьи). */
    fun wiki(query: String, base: String = "https://ru.wikipedia.org"): List<Pair<String, String>> {
        val url = base + "/w/api.php?action=query&generator=search&gsrsearch=" +
            URLEncoder.encode(query, "UTF-8") +
            "&gsrlimit=3&prop=extracts&exintro=1&explaintext=1&exchars=800&redirects=1&format=json"
        val conn = URL(url).openConnection() as HttpURLConnection
        conn.requestMethod = "GET"
        conn.connectTimeout = 10000
        conn.readTimeout = 10000
        conn.setRequestProperty("User-Agent", "MyOfflineAI/1.0 (personal learning app)")
        try {
            if (conn.responseCode != 200) throw IOException("HTTP " + conn.responseCode)
            val body = conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
            val pages = JSONObject(body).optJSONObject("query")?.optJSONObject("pages")
                ?: return emptyList()
            val found = ArrayList<Triple<Int, String, String>>()
            val keys = pages.keys()
            while (keys.hasNext()) {
                val p = pages.getJSONObject(keys.next())
                found.add(Triple(p.optInt("index", 99), p.optString("title"), p.optString("extract").trim()))
            }
            return found.sortedBy { it.first }
                .filter { it.third.isNotEmpty() }
                .map { Pair(it.second, it.third) }
        } finally {
            conn.disconnect()
        }
    }
}
'''

MAIN = r'''package com.example.llama

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.provider.AlarmClock
import android.provider.OpenableColumns
import android.util.Log
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import android.widget.Toast
import androidx.activity.addCallback
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.arm.aichat.AiChat
import com.arm.aichat.InferenceEngine
import com.arm.aichat.gguf.GgufMetadata
import com.arm.aichat.gguf.GgufMetadataReader
import com.google.android.material.floatingactionbutton.FloatingActionButton
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.io.FileOutputStream
import java.io.InputStream
import java.util.UUID

class MainActivity : AppCompatActivity() {

    private lateinit var ggufTv: TextView
    private lateinit var messagesRv: RecyclerView
    private lateinit var userInputEt: EditText
    private lateinit var userActionFab: FloatingActionButton
    private lateinit var attachBtn: Button
    private lateinit var newChatBtn: Button
    private lateinit var chatsBtn: Button

    private lateinit var engine: InferenceEngine
    private lateinit var store: ChatStore
    private var generationJob: Job? = null

    private var isModelReady = false
    private var modelFile: File? = null
    private var modelTitle: String = ""
    private var currentChat: ChatStore.Chat? = null
    private var busy = false

    private val messages = mutableListOf<Message>()
    private val lastAssistantMsg = StringBuilder()
    private val messageAdapter = MessageAdapter(messages)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContentView(R.layout.activity_main)
        onBackPressedDispatcher.addCallback { Log.w(TAG, "Ignore back press for simplicity") }

        store = ChatStore(File(filesDir, "chats"))

        ggufTv = findViewById(R.id.gguf)
        messagesRv = findViewById(R.id.messages)
        messagesRv.layoutManager = LinearLayoutManager(this).apply { stackFromEnd = true }
        messagesRv.adapter = messageAdapter
        userInputEt = findViewById(R.id.user_input)
        userActionFab = findViewById(R.id.fab)
        attachBtn = findViewById(R.id.btn_attach)
        newChatBtn = findViewById(R.id.btn_new_chat)
        chatsBtn = findViewById(R.id.btn_chats)

        lifecycleScope.launch(Dispatchers.Default) {
            engine = AiChat.getInferenceEngine(applicationContext)
            autoLoadModel()
        }

        userActionFab.setOnClickListener {
            if (isModelReady) {
                handleUserInput()
            } else {
                getContent.launch(arrayOf("*/*"))
            }
        }

        attachBtn.setOnClickListener {
            if (canAct()) getText.launch(arrayOf("text/*")) else notReady()
        }
        newChatBtn.setOnClickListener {
            if (canAct()) {
                saveCurrent()
                val c = currentChat
                openChat(store.newChat(c?.sysName ?: "", c?.sysText ?: ""), true)
            } else {
                notReady()
            }
        }
        chatsBtn.setOnClickListener {
            if (canAct()) showChats() else notReady()
        }
    }

    private fun canAct() = isModelReady && !busy && userInputEt.isEnabled

    private fun notReady() {
        Toast.makeText(this, "Сначала выбери модель и дождись ответа", Toast.LENGTH_SHORT).show()
    }

    private fun prefs() = getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    private fun refreshStatus() {
        val chat = currentChat
        val sb = StringBuilder("Модель: " + modelTitle)
        if (chat != null) {
            sb.append("\nЧат: " + chat.title)
            if (chat.sysName.isNotEmpty()) {
                sb.append("\nФайл: " + chat.sysName + " (" + chat.sysText.length + " симв.)")
            }
        }
        ggufTv.text = sb.toString()
    }

    private val getContent = registerForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri ->
        Log.i(TAG, "Selected file uri:\n $uri")
        uri?.let { handleSelectedModel(it) }
    }

    private val getText = registerForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri ->
        uri?.let { handleSelectedText(it) }
    }

    private fun displayName(uri: Uri): String {
        contentResolver.query(uri, null, null, null, null)?.use { c ->
            val i = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
            if (i >= 0 && c.moveToFirst()) return c.getString(i)
        }
        return "файл.txt"
    }

    // ---------- Память (заметки) ----------

    private fun notesFile() = File(filesDir, "memory.txt")

    private fun readNotes(): String {
        return try {
            if (notesFile().exists()) notesFile().readText(Charsets.UTF_8).trim() else ""
        } catch (e: Exception) {
            ""
        }
    }

    private fun appendNote(note: String) {
        try {
            val old = readNotes()
            val all = if (old.isEmpty()) note else old + "\n" + note
            notesFile().writeText(all.takeLast(MAX_NOTES_CHARS), Charsets.UTF_8)
        } catch (e: Exception) {
            Log.e(TAG, "Cannot save note", e)
        }
    }

    private fun historyTail(chat: ChatStore.Chat): String {
        val lines = ArrayList<String>()
        var total = 0
        var i = chat.msgs.size - 1
        while (i >= 0 && total < HISTORY_CHARS) {
            val (u, t) = chat.msgs[i]
            val line = (if (u) "Пользователь: " else "Ассистент: ") + t.take(300).replace("\n", " ")
            lines.add(line)
            total += line.length
            i--
        }
        lines.reverse()
        return lines.joinToString("\n")
    }

    private fun buildSystem(chat: ChatStore.Chat): String {
        val sb = StringBuilder()
        if (chat.sysText.isNotBlank()) sb.append(chat.sysText)
        val notes = readNotes()
        if (notes.isNotBlank()) {
            if (sb.isNotEmpty()) sb.append("\n\n")
            sb.append("ЗАМЕТКИ О ПОЛЬЗОВАТЕЛЕ (он просил это запомнить):\n").append(notes)
        }
        val tail = historyTail(chat)
        if (tail.isNotBlank()) {
            if (sb.isNotEmpty()) sb.append("\n\n")
            sb.append("ПРОШЛАЯ ЧАСТЬ ЭТОГО РАЗГОВОРА (для памяти, не пересказывай её):\n").append(tail)
        }
        return sb.toString()
    }

    // ---------- Чаты ----------

    private fun saveCurrent() {
        val chat = currentChat ?: return
        chat.msgs.clear()
        for (m in messages) {
            if (m.content.isNotBlank()) chat.msgs.add(Pair(m.isUser, m.content))
        }
        if (chat.msgs.isEmpty()) return
        if (chat.title == DEFAULT_TITLE) {
            val first = chat.msgs.firstOrNull { it.first }
            if (first != null) {
                chat.title = first.second.replace("\n", " ").take(30)
                refreshStatus()
            }
        }
        try {
            store.save(chat)
        } catch (e: Exception) {
            Log.e(TAG, "Cannot save chat", e)
        }
    }

    private fun openChat(chat: ChatStore.Chat, reload: Boolean) {
        val file = modelFile ?: return
        busy = true
        userInputEt.isEnabled = false
        userActionFab.isEnabled = false
        userInputEt.hint = "Готовлю чат..."

        currentChat = chat
        messages.clear()
        for ((u, t) in chat.msgs) {
            messages.add(Message(UUID.randomUUID().toString(), t, u))
        }
        messageAdapter.notifyDataSetChanged()
        messagesRv.scrollToPosition(maxOf(messages.size - 1, 0))
        refreshStatus()
        prefs().edit().putString(PREF_LAST_CHAT, chat.id).apply()

        lifecycleScope.launch(Dispatchers.IO) {
            try {
                if (reload) {
                    engine.cleanUp()
                    engine.loadModel(file.path)
                }
                val sys = buildSystem(chat)
                if (sys.isNotBlank()) {
                    engine.setSystemPrompt(sys)
                }
                withContext(Dispatchers.Main) {
                    userInputEt.hint = "Напиши сообщение"
                    userInputEt.isEnabled = true
                    userActionFab.isEnabled = true
                }
            } catch (e: Exception) {
                Log.e(TAG, "Open chat failed", e)
                withContext(Dispatchers.Main) {
                    userInputEt.hint = "Ошибка. Перезапусти приложение"
                    Toast.makeText(this@MainActivity, "Ошибка: " + e.message, Toast.LENGTH_LONG).show()
                }
            } finally {
                busy = false
            }
        }
    }

    private fun showChats() {
        saveCurrent()
        val list = store.list()
        if (list.isEmpty()) {
            Toast.makeText(this, "Пока нет сохранённых чатов", Toast.LENGTH_SHORT).show()
            return
        }
        val titles = list.map { it.title }.toTypedArray()
        val dlg = AlertDialog.Builder(this)
            .setTitle("Чаты (долгое нажатие: удалить)")
            .setItems(titles) { _, which -> openSelected(list[which].id) }
            .setNegativeButton("Закрыть", null)
            .create()
        dlg.show()
        dlg.listView.setOnItemLongClickListener { _, _, pos, _ ->
            dlg.dismiss()
            confirmDelete(list[pos])
            true
        }
    }

    private fun openSelected(id: String) {
        if (id == currentChat?.id) return
        saveCurrent()
        val chat = store.load(id)
        if (chat == null) {
            Toast.makeText(this, "Не удалось открыть чат", Toast.LENGTH_SHORT).show()
            return
        }
        openChat(chat, true)
    }

    private fun confirmDelete(meta: ChatMeta) {
        AlertDialog.Builder(this)
            .setTitle("Удалить чат?")
            .setMessage(meta.title)
            .setPositiveButton("Удалить") { _, _ ->
                store.delete(meta.id)
                if (meta.id == currentChat?.id) {
                    val c = currentChat
                    currentChat = null
                    openChat(store.newChat(c?.sysName ?: "", c?.sysText ?: ""), true)
                }
                Toast.makeText(this, "Удалено", Toast.LENGTH_SHORT).show()
            }
            .setNegativeButton("Отмена", null)
            .show()
    }

    private fun handleSelectedText(uri: Uri) {
        lifecycleScope.launch(Dispatchers.IO) {
            val raw = try {
                contentResolver.openInputStream(uri)?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }
            } catch (e: Exception) {
                Log.e(TAG, "Cannot read text file", e)
                null
            }
            withContext(Dispatchers.Main) {
                if (raw.isNullOrBlank()) {
                    Toast.makeText(this@MainActivity, "Не смог прочитать файл или он пустой", Toast.LENGTH_LONG).show()
                } else {
                    val trimmed = raw.trim()
                    val text = if (trimmed.length > MAX_TEXT_CHARS) trimmed.take(MAX_TEXT_CHARS) else trimmed
                    saveCurrent()
                    openChat(store.newChat(displayName(uri), text), true)
                }
            }
        }
    }

    // ---------- Модель ----------

    private suspend fun autoLoadModel() {
        val path = prefs().getString(PREF_MODEL, null) ?: return
        val file = File(path)
        if (!file.exists()) return
        withContext(Dispatchers.Main) {
            userActionFab.isEnabled = false
            userInputEt.hint = "Загружаю модель..."
            ggufTv.text = "Загружаю модель..."
        }
        try {
            withContext(Dispatchers.IO) { engine.loadModel(file.path) }
            val lastId = prefs().getString(PREF_LAST_CHAT, null)
            val chat = (if (lastId != null) store.load(lastId) else null) ?: store.newChat("", "")
            withContext(Dispatchers.Main) {
                modelFile = file
                modelTitle = file.name
                isModelReady = true
                userActionFab.setImageResource(R.drawable.outline_send_24)
                openChat(chat, false)
            }
        } catch (e: Exception) {
            Log.e(TAG, "Auto load failed", e)
            withContext(Dispatchers.Main) {
                userActionFab.isEnabled = true
                userInputEt.hint = "Сначала выбери файл модели"
                ggufTv.text = "Выбери файл модели (.gguf) кнопкой внизу справа"
            }
        }
    }

    private fun handleSelectedModel(uri: Uri) {
        userActionFab.isEnabled = false
        userInputEt.hint = "Читаю модель..."
        ggufTv.text = "Читаю файл модели..."

        lifecycleScope.launch(Dispatchers.IO) {
            Log.i(TAG, "Parsing GGUF metadata...")
            contentResolver.openInputStream(uri)?.use {
                GgufMetadataReader.create().readStructuredMetadata(it)
            }?.let { metadata ->
                val modelName = metadata.filename() + FILE_EXTENSION_GGUF
                contentResolver.openInputStream(uri)?.use { input ->
                    ensureModelFile(modelName, input)
                }?.let { file ->
                    loadModel(modelName, file)
                    prefs().edit().putString(PREF_MODEL, file.path).apply()

                    withContext(Dispatchers.Main) {
                        modelFile = file
                        modelTitle = modelName
                        isModelReady = true
                        userActionFab.setImageResource(R.drawable.outline_send_24)
                        openChat(store.newChat("", ""), false)
                    }
                }
            }
        }
    }

    private suspend fun ensureModelFile(modelName: String, input: InputStream) =
        withContext(Dispatchers.IO) {
            File(ensureModelsDirectory(), modelName).also { file ->
                if (!file.exists()) {
                    Log.i(TAG, "Start copying file to $modelName")
                    withContext(Dispatchers.Main) {
                        userInputEt.hint = "Копирую модель..."
                    }
                    FileOutputStream(file).use { input.copyTo(it) }
                    Log.i(TAG, "Finished copying file to $modelName")
                } else {
                    Log.i(TAG, "File already exists $modelName")
                }
            }
        }

    private suspend fun loadModel(modelName: String, modelFile: File) =
        withContext(Dispatchers.IO) {
            Log.i(TAG, "Loading model $modelName")
            withContext(Dispatchers.Main) {
                userInputEt.hint = "Загружаю модель..."
            }
            engine.loadModel(modelFile.path)
        }

    // ---------- Сообщения ----------

    private fun localReply(text: String) {
        messages.add(Message(UUID.randomUUID().toString(), text, false))
        messageAdapter.notifyDataSetChanged()
        messagesRv.scrollToPosition(messages.size - 1)
        saveCurrent()
    }

    private fun handleUserInput() {
        val userMsg = userInputEt.text.toString().trim()
        if (userMsg.isEmpty()) {
            Toast.makeText(this, "Сообщение пустое", Toast.LENGTH_SHORT).show()
            return
        }
        userInputEt.text = null
        messages.add(Message(UUID.randomUUID().toString(), userMsg, true))

        val low = userMsg.lowercase()
        if (userMsg.startsWith("=")) {
            val r = Calc.eval(userMsg.substring(1))
            localReply(if (r != null) "Калькулятор: " + r else "Калькулятор: не понял выражение")
            return
        }
        if (low.startsWith("/запомни")) {
            val note = userMsg.substring("/запомни".length).trim()
            if (note.isEmpty()) {
                localReply("Напиши, что запомнить. Например: /запомни я учусь в 7 классе")
            } else {
                appendNote(note)
                localReply("Запомнила: " + note + "\nЗаметка будет учитываться в новых чатах и при открытии чатов.")
            }
            return
        }
        if (low == "/память") {
            val n = readNotes()
            localReply(if (n.isBlank()) "Память пуста." else "Я помню:\n" + n)
            return
        }
        if (low == "/забудь") {
            notesFile().delete()
            localReply("Стёрла все заметки.")
            return
        }

        if (low.startsWith("/internet")) {
            val q = userMsg.substring("/internet".length).trim()
            if (q.isEmpty()) {
                localReply("Напиши вопрос после команды. Например: /internet сколько живут черепахи")
            } else {
                searchWeb(q)
            }
            return
        }
        if (low.startsWith("/открой")) {
            val a = userMsg.substring("/открой".length).trim()
            localReply(if (a.isEmpty()) "Напиши название приложения. Например: /открой камера" else performAction("open", a))
            return
        }
        if (low.startsWith("/найди")) {
            val a = userMsg.substring("/найди".length).trim()
            localReply(if (a.isEmpty()) "Напиши, что искать. Например: /найди рецепт борща" else performAction("search", a))
            return
        }
        if (low.startsWith("/будильник")) {
            val a = userMsg.substring("/будильник".length).trim()
            localReply(performAction("alarm", a))
            return
        }
        if (low.startsWith("/таймер")) {
            val a = userMsg.substring("/таймер".length).trim()
            localReply(performAction("timer", a))
            return
        }
        if (low == "/помощь") {
            localReply(HELP_TEXT)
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
        saveCurrent()
        userInputEt.isEnabled = true
        userActionFab.isEnabled = true
        val act = ACTION_REGEX.find(text)
        if (completed && act != null) {
            askAction(act.groupValues[1].lowercase(), act.groupValues[2].trim())
        }
    }

    private fun setLastMessage(text: String) {
        val n = messages.size
        if (n > 0) {
            messages.removeAt(n - 1).copy(content = text).let { messages.add(it) }
            messageAdapter.notifyDataSetChanged()
            messagesRv.scrollToPosition(messages.size - 1)
        }
    }

    private fun searchWeb(q: String) {
        userInputEt.isEnabled = false
        userActionFab.isEnabled = false
        messages.add(Message(UUID.randomUUID().toString(), "Ищу в интернете (Википедия)...", false))
        messageAdapter.notifyDataSetChanged()
        messagesRv.scrollToPosition(messages.size - 1)

        lifecycleScope.launch(Dispatchers.IO) {
            val result = try {
                WebSearch.wiki(q)
            } catch (e: Exception) {
                Log.e(TAG, "Web search failed", e)
                null
            }
            withContext(Dispatchers.Main) {
                if (result == null) {
                    setLastMessage("Не получилось выйти в интернет: нет связи или сервис не отвечает.")
                    saveCurrent()
                    userInputEt.isEnabled = true
                    userActionFab.isEnabled = true
                } else if (result.isEmpty()) {
                    setLastMessage("В Википедии ничего не нашлось по запросу: " + q)
                    saveCurrent()
                    userInputEt.isEnabled = true
                    userActionFab.isEnabled = true
                } else {
                    val sb = StringBuilder()
                    for ((title, extract) in result) {
                        sb.append("Статья «" + title + "»: " + extract + "\n\n")
                    }
                    val data = sb.toString().take(2200)
                    setLastMessage("Нашла в Википедии: " + result.joinToString(", ") { it.first })
                    generate(
                        "Вопрос пользователя: " + q + "\n\nДанные из интернета (Википедия):\n" + data +
                            "\nОтветь на вопрос, используя ТОЛЬКО эти данные. Если ответа в них нет, прямо скажи, что не нашла. В конце напиши: Источник: Википедия.",
                        0
                    )
                }
            }
        }
    }

    private fun findApp(query: String): Pair<String, String>? {
        val pm = packageManager
        val intent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        val apps = pm.queryIntentActivities(intent, 0)
        var q = query.trim().lowercase()
        val aliases = mapOf(
            "хром" to "chrome", "ютуб" to "youtube", "телеграм" to "telegram",
            "телеграмм" to "telegram", "ватсап" to "whatsapp", "вк" to "vk"
        )
        q = aliases[q] ?: q
        var best: Pair<String, String>? = null
        for (ri in apps) {
            val label = ri.loadLabel(pm).toString()
            val l = label.lowercase()
            val pkg = ri.activityInfo.packageName
            if (l == q) return Pair(label, pkg)
            if (best == null && q.isNotEmpty() && (l.contains(q) || (l.length >= 3 && q.contains(l)))) {
                best = Pair(label, pkg)
            }
        }
        return best
    }

    private fun performAction(kind: String, arg: String): String {
        return try {
            when (kind) {
                "open" -> {
                    val app = findApp(arg) ?: return "Не нашла приложение: " + arg
                    val i = packageManager.getLaunchIntentForPackage(app.second)
                        ?: return "Это приложение нельзя открыть: " + app.first
                    startActivity(i)
                    "Открываю: " + app.first
                }
                "url" -> {
                    val u = arg.trim()
                    if (!(u.startsWith("http://") || u.startsWith("https://"))) {
                        return "Разрешены только ссылки, которые начинаются с http или https"
                    }
                    startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(u)))
                    "Открываю ссылку"
                }
                "search" -> {
                    val q = arg.trim()
                    if (q.isEmpty()) return "Нечего искать"
                    startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://www.google.com/search?q=" + Uri.encode(q))))
                    "Ищу в браузере: " + q
                }
                "alarm" -> {
                    val m = Regex("(\\d{1,2})[:.](\\d{2})").find(arg)
                        ?: return "Напиши время так: /будильник 07:30"
                    val h = m.groupValues[1].toInt()
                    val min = m.groupValues[2].toInt()
                    if (h > 23 || min > 59) return "Такого времени не бывает"
                    val i = Intent(AlarmClock.ACTION_SET_ALARM)
                        .putExtra(AlarmClock.EXTRA_HOUR, h)
                        .putExtra(AlarmClock.EXTRA_MINUTES, min)
                        .putExtra(AlarmClock.EXTRA_MESSAGE, "Будильник")
                    startActivity(i)
                    "Ставлю будильник на " + m.groupValues[1].padStart(2, '0') + ":" + m.groupValues[2]
                }
                "timer" -> {
                    val mins = arg.trim().toIntOrNull()
                        ?: return "Напиши минуты числом: /таймер 10"
                    if (mins < 1 || mins > 1440) return "Таймер от 1 до 1440 минут"
                    val i = Intent(AlarmClock.ACTION_SET_TIMER)
                        .putExtra(AlarmClock.EXTRA_LENGTH, mins * 60)
                        .putExtra(AlarmClock.EXTRA_MESSAGE, "Таймер")
                    startActivity(i)
                    "Ставлю таймер на " + mins + " мин."
                }
                else -> "Не знаю такого действия"
            }
        } catch (e: Exception) {
            Log.e(TAG, "Action failed", e)
            "Не получилось: " + e.message
        }
    }

    private fun askAction(kind: String, arg: String) {
        val what = when (kind) {
            "open" -> "Открыть приложение: " + arg
            "url" -> "Открыть ссылку: " + arg
            "search" -> "Найти в браузере: " + arg
            "alarm" -> "Поставить будильник на " + arg
            "timer" -> "Поставить таймер на " + arg + " мин."
            else -> return
        }
        AlertDialog.Builder(this)
            .setTitle("Нейросеть просит действие")
            .setMessage(what)
            .setPositiveButton("Разрешить") { _, _ -> localReply(performAction(kind, arg)) }
            .setNegativeButton("Отклонить") { _, _ -> localReply("Действие отклонено.") }
            .show()
    }

    private fun ensureModelsDirectory() =
        File(filesDir, DIRECTORY_MODELS).also {
            if (it.exists() && !it.isDirectory) { it.delete() }
            if (!it.exists()) { it.mkdir() }
        }

    override fun onStop() {
        generationJob?.cancel()
        saveCurrent()
        super.onStop()
    }

    override fun onDestroy() {
        if (::engine.isInitialized) engine.destroy()
        super.onDestroy()
    }

    companion object {
        private val TAG = MainActivity::class.java.simpleName

        private const val DIRECTORY_MODELS = "models"
        private const val FILE_EXTENSION_GGUF = ".gguf"
        private const val MAX_TEXT_CHARS = 6000
        private const val MAX_NOTES_CHARS = 1000
        private const val HISTORY_CHARS = 1500
        private const val MAX_TOOL_DEPTH = 3
        private const val PREFS = "llama_prefs"
        private const val PREF_MODEL = "model_path"
        private const val PREF_LAST_CHAT = "last_chat"
        private val CALC_REGEX = Regex("\\[\\[calc:([^\\]]*)\\]\\]", RegexOption.IGNORE_CASE)
        private val ACTION_REGEX = Regex("\\[\\[(open|url|search|alarm|timer):([^\\]]*)\\]\\]", RegexOption.IGNORE_CASE)
        private const val HELP_TEXT = "Команды:\n" +
            "= 2+2*3  точный калькулятор\n" +
            "/internet вопрос  поиск в Википедии\n" +
            "/открой камера  открыть приложение\n" +
            "/найди рецепт борща  поиск в браузере\n" +
            "/будильник 07:30\n" +
            "/таймер 10  (минуты)\n" +
            "/запомни текст, /память, /забудь  заметки обо мне\n" +
            "Кнопки: Чаты, Новый, + Файл .txt"
    }
}

fun GgufMetadata.filename() = when {
    basic.name != null -> {
        basic.name?.let { name ->
            basic.sizeLabel?.let { size ->
                "$name-$size"
            } ?: name
        }
    }
    architecture?.architecture != null -> {
        architecture?.architecture?.let { arch ->
            basic.uuid?.let { uuid ->
                "$arch-$uuid"
            } ?: "$arch-${System.currentTimeMillis()}"
        }
    }
    else -> {
        "model-${System.currentTimeMillis().toHexString()}"
    }
}
'''

XML = r'''<?xml version="1.0" encoding="utf-8"?>
<androidx.constraintlayout.widget.ConstraintLayout xmlns:android="http://schemas.android.com/apk/res/android"
    xmlns:app="http://schemas.android.com/apk/res-auto"
    xmlns:tools="http://schemas.android.com/tools"
    android:id="@+id/main"
    android:background="@color/app_bg"
    android:layout_height="match_parent"
    android:layout_width="match_parent">

    <LinearLayout
        android:fitsSystemWindows="true"
        android:layout_width="match_parent"
        android:layout_height="match_parent"
        android:orientation="vertical"
        android:layout_marginEnd="4dp"
        tools:context=".MainActivity">

        <LinearLayout
            android:layout_width="match_parent"
            android:layout_height="wrap_content"
            android:orientation="horizontal"
            android:paddingStart="12dp"
            android:paddingTop="8dp"
            android:paddingEnd="8dp">

            <Button
                android:id="@+id/btn_chats"
                style="@style/Widget.Material3.Button.TonalButton"
                android:layout_width="0dp"
                android:layout_weight="1"
                android:layout_height="wrap_content"
                android:paddingHorizontal="8dp"
                android:text="Чаты" />

            <Button
                android:id="@+id/btn_new_chat"
                style="@style/Widget.Material3.Button.TonalButton"
                android:layout_width="0dp"
                android:layout_weight="1"
                android:layout_height="wrap_content"
                android:layout_marginStart="8dp"
                android:paddingHorizontal="8dp"
                android:text="Новый" />

            <Button
                android:id="@+id/btn_attach"
                style="@style/Widget.Material3.Button.TonalButton"
                android:layout_width="0dp"
                android:layout_weight="1.3"
                android:layout_height="wrap_content"
                android:layout_marginStart="8dp"
                android:paddingHorizontal="8dp"
                android:text="+ Файл .txt" />

        </LinearLayout>

        <TextView
            android:id="@+id/gguf"
            android:layout_width="match_parent"
            android:layout_height="wrap_content"
            android:padding="12dp"
            android:maxLines="3"
            android:ellipsize="end"
            android:textColor="@color/app_hint"
            android:textSize="12sp"
            android:text="Нажми на кнопку внизу справа и выбери файл модели (.gguf)" />

        <com.google.android.material.divider.MaterialDivider
            android:layout_width="match_parent"
            android:layout_height="2dp"
            android:layout_marginHorizontal="16dp" />

        <androidx.recyclerview.widget.RecyclerView
            android:id="@+id/messages"
            android:layout_width="match_parent"
            android:layout_height="0dp"
            android:layout_weight="1"
            android:fadeScrollbars="false"
            android:scrollbars="vertical"
            app:reverseLayout="true"
            tools:listitem="@layout/item_message_assistant"/>

        <LinearLayout
            android:layout_width="match_parent"
            android:layout_height="wrap_content"
            android:layout_marginStart="12dp"
            android:layout_marginEnd="8dp"
            android:layout_marginTop="4dp"
            android:layout_marginBottom="8dp"
            android:background="@drawable/bg_input"
            android:gravity="center_vertical"
            android:orientation="horizontal"
            android:paddingStart="20dp"
            android:paddingEnd="4dp">

            <EditText
                android:id="@+id/user_input"
                android:enabled="false"
                android:layout_width="0dp"
                android:layout_weight="1"
                android:layout_height="wrap_content"
                android:minHeight="52dp"
                android:background="@null"
                android:maxLines="5"
                android:textColor="@color/app_text"
                android:textColorHint="@color/app_hint"
                android:textSize="16sp"
                android:hint="Сначала выбери файл модели" />

            <com.google.android.material.floatingactionbutton.FloatingActionButton
                android:id="@+id/fab"
                android:enabled="true"
                style="@style/Widget.Material3.FloatingActionButton.Primary"
                android:layout_width="wrap_content"
                android:layout_height="wrap_content"
                android:layout_margin="6dp"
                app:fabSize="mini"
                app:elevation="0dp"
                app:backgroundTint="@color/accent"
                app:tint="@color/white"
                android:src="@drawable/outline_folder_open_24" />

        </LinearLayout>

    </LinearLayout>
</androidx.constraintlayout.widget.ConstraintLayout>
'''

THEMES = r'''<?xml version="1.0" encoding="utf-8"?>
<resources>

    <style name="Base.Theme.AiChatSample" parent="Theme.Material3.DayNight.NoActionBar">
        <item name="colorPrimary">@color/accent</item>
        <item name="colorOnPrimary">@color/white</item>
        <item name="colorSecondaryContainer">@color/bubble_user</item>
        <item name="colorOnSecondaryContainer">@color/app_text</item>
        <item name="colorSurface">@color/app_bg</item>
        <item name="colorOnSurface">@color/app_text</item>
        <item name="android:colorBackground">@color/app_bg</item>
        <item name="android:windowBackground">@color/app_bg</item>
    </style>

    <style name="Theme.AiChatSample" parent="Base.Theme.AiChatSample" />
</resources>
'''

COLORS = r'''<?xml version="1.0" encoding="utf-8"?>
<resources>
    <color name="app_bg">#FFFAF9F5</color>
    <color name="app_text">#FF1F1E1D</color>
    <color name="app_hint">#FF8A8880</color>
    <color name="bubble_user">#FFEFEBE0</color>
    <color name="accent">#FFD97757</color>
</resources>
'''

COLORS_NIGHT = r'''<?xml version="1.0" encoding="utf-8"?>
<resources>
    <color name="app_bg">#FF262624</color>
    <color name="app_text">#FFECE9E1</color>
    <color name="app_hint">#FF9A978E</color>
    <color name="bubble_user">#FF3A3935</color>
    <color name="accent">#FFD97757</color>
</resources>
'''

BG_USER = r'''<shape xmlns:android="http://schemas.android.com/apk/res/android" android:shape="rectangle">
    <solid android:color="@color/bubble_user" />
    <corners
        android:topLeftRadius="20dp"
        android:topRightRadius="20dp"
        android:bottomLeftRadius="20dp"
        android:bottomRightRadius="6dp" />
</shape>
'''

BG_INPUT = r'''<shape xmlns:android="http://schemas.android.com/apk/res/android" android:shape="rectangle">
    <solid android:color="@color/bubble_user" />
    <corners android:radius="28dp" />
</shape>
'''

ITEM_USER = r'''<?xml version="1.0" encoding="utf-8"?>
<LinearLayout xmlns:android="http://schemas.android.com/apk/res/android"
    android:layout_width="match_parent"
    android:layout_height="wrap_content"
    android:layout_marginStart="48dp"
    android:layout_marginEnd="16dp"
    android:layout_marginVertical="6dp"
    android:gravity="end">

    <TextView
        android:id="@+id/msg_content"
        android:layout_width="wrap_content"
        android:layout_height="wrap_content"
        android:background="@drawable/bg_user_message"
        android:paddingHorizontal="16dp"
        android:paddingVertical="10dp"
        android:textColor="@color/app_text"
        android:textIsSelectable="true"
        android:textSize="16sp" />
</LinearLayout>
'''

ITEM_ASSISTANT = r'''<?xml version="1.0" encoding="utf-8"?>
<LinearLayout xmlns:android="http://schemas.android.com/apk/res/android"
    android:layout_width="match_parent"
    android:layout_height="wrap_content"
    android:layout_marginStart="16dp"
    android:layout_marginEnd="24dp"
    android:layout_marginVertical="8dp"
    android:gravity="start">

    <TextView
        android:id="@+id/msg_content"
        android:layout_width="wrap_content"
        android:layout_height="wrap_content"
        android:lineSpacingMultiplier="1.15"
        android:textColor="@color/app_text"
        android:textIsSelectable="true"
        android:textSize="16sp" />
</LinearLayout>
'''

base = pathlib.Path("llama.cpp/examples/llama.android/app/src/main")
kt = base / "java/com/example/llama"
res = base / "res"
(res / "values-night").mkdir(parents=True, exist_ok=True)

def w(path, text):
    path.write_text(text, encoding="utf-8")

w(kt / "Calc.kt", CALC)
w(kt / "ChatStore.kt", STORE)
w(kt / "WebSearch.kt", WEB)
w(kt / "MainActivity.kt", MAIN)
w(res / "layout/activity_main.xml", XML)
w(res / "layout/item_message_user.xml", ITEM_USER)
w(res / "layout/item_message_assistant.xml", ITEM_ASSISTANT)
w(res / "values/themes.xml", THEMES)
w(res / "values/colors_ui.xml", COLORS)
w(res / "values-night/colors_ui.xml", COLORS_NIGHT)
w(res / "drawable/bg_user_message.xml", BG_USER)
w(res / "drawable/bg_input.xml", BG_INPUT)

mf = base / "AndroidManifest.xml"
m = mf.read_text(encoding="utf-8")
if "permission.INTERNET" not in m:
    block = """    <uses-permission android:name="android.permission.INTERNET" />
    <uses-permission android:name="com.android.alarm.permission.SET_ALARM" />

    <queries>
        <intent>
            <action android:name="android.intent.action.MAIN" />
            <category android:name="android.intent.category.LAUNCHER" />
        </intent>
    </queries>

"""
    assert "    <application" in m
    m = m.replace("    <application", block + "    <application", 1)
    mf.write_text(m, encoding="utf-8")

ad = kt / "MessageAdapter.kt"
a = ad.read_text(encoding="utf-8")
old = "textView.text = message.content"
assert old in a
a = a.replace(old, 'textView.text = if (message.content.isEmpty() && !message.isUser) "\u2026" else message.content')
ad.write_text(a, encoding="utf-8")
print("Stage 4 patched")
