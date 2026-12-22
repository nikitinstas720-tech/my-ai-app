import pathlib
import time
import urllib.request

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

data class ChatMeta(val id: String, val title: String, val updated: Long, val text: String)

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
            val all = c.msgs.joinToString("\n") { it.second }.lowercase().take(20000)
            out.add(ChatMeta(c.id, c.title, c.updated, all))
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

import android.content.ClipData
import android.content.ClipboardManager
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.os.Environment
import android.os.Process
import android.provider.AlarmClock
import android.provider.MediaStore
import android.provider.OpenableColumns
import android.speech.RecognizerIntent
import android.text.Editable
import android.text.TextWatcher
import android.util.Log
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.ImageButton
import android.widget.LinearLayout
import android.widget.ListView
import android.widget.EditText
import android.widget.PopupMenu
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
    private lateinit var attachBtn: ImageButton
    private lateinit var newChatBtn: ImageButton
    private lateinit var micBtn: ImageButton
    private lateinit var chatsBtn: Button

    private lateinit var engine: InferenceEngine
    private lateinit var store: ChatStore
    private var generationJob: Job? = null

    private var isModelReady = false
    private var modelFile: File? = null
    private var modelTitle: String = ""
    private var currentChat: ChatStore.Chat? = null
    private var busy = false
    private var generating = false

    private val messages = mutableListOf<Message>()
    private val lastAssistantMsg = StringBuilder()
    private val messageAdapter = MessageAdapter(messages)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContentView(R.layout.activity_main)
        onBackPressedDispatcher.addCallback { Log.w(TAG, "Ignore back press for simplicity") }

        store = ChatStore(File(filesDir, "chats"))
        ThinkFormat.show = prefs().getBoolean("show_think", false)

        ggufTv = findViewById(R.id.gguf)
        messagesRv = findViewById(R.id.messages)
        messagesRv.layoutManager = LinearLayoutManager(this).apply { stackFromEnd = true }
        messagesRv.adapter = messageAdapter
        userInputEt = findViewById(R.id.user_input)
        userActionFab = findViewById(R.id.fab)
        attachBtn = findViewById(R.id.btn_attach)
        newChatBtn = findViewById(R.id.btn_new_chat)
        micBtn = findViewById(R.id.btn_mic)
        chatsBtn = findViewById(R.id.btn_chats)

        lifecycleScope.launch(Dispatchers.Default) {
            engine = AiChat.getInferenceEngine(applicationContext)
            autoLoadModel()
        }

        userActionFab.setOnClickListener {
            if (generating) {
                generationJob?.cancel()
            } else if (isModelReady) {
                handleUserInput()
            } else {
                getContent.launch(arrayOf("*/*"))
            }
        }

        attachBtn.setOnClickListener {
            if (canAct()) showAttachMenu() else notReady()
        }
        micBtn.setOnClickListener {
            if (userInputEt.isEnabled) startVoice() else notReady()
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

    // ---------- Скрепка, промты, голос ----------

    private fun showAttachMenu() {
        val pm = PopupMenu(this, attachBtn)
        pm.menu.add(0, 1, 0, "Библиотека промтов")
        pm.menu.add(0, 2, 1, "Свой файл .txt")
        pm.menu.add(0, 3, 2, "Фото: распознать текст")
        pm.menu.add(0, 4, 3, "Сохранить код из ответа (.py)")
        pm.menu.add(0, 5, 4, "Копировать последний ответ")
        pm.menu.add(0, 6, 5, "Сменить модель")
        pm.menu.add(0, 7, 6, "Выйти и освободить память")
        pm.menu.add(0, 8, 7, if (ThinkFormat.show) "Размышления: скрыть" else "Размышления: показать")
        pm.setOnMenuItemClickListener { item ->
            when (item.itemId) {
                1 -> showPromptLibrary()
                2 -> getText.launch(arrayOf("text/*"))
                3 -> pickImage.launch("image/*")
                4 -> saveLastCode()
                5 -> copyLastAnswer()
                6 -> showModels()
                7 -> exitApp()
                8 -> toggleThink()
            }
            true
        }
        pm.show()
    }

    private fun showPromptLibrary() {
        val titles = PROMPTS.map { it.first }.toTypedArray()
        AlertDialog.Builder(this)
            .setTitle("Библиотека промтов")
            .setItems(titles) { _, which -> usePrompt(PROMPTS[which]) }
            .setNegativeButton("Закрыть", null)
            .show()
    }

    private fun usePrompt(p: Pair<String, String>) {
        val text = try {
            assets.open("prompts/" + p.second).bufferedReader(Charsets.UTF_8).use { it.readText() }.trim()
        } catch (e: Exception) {
            Log.e(TAG, "Cannot read prompt", e)
            null
        }
        if (text.isNullOrBlank()) {
            Toast.makeText(this, "Не удалось открыть промт", Toast.LENGTH_SHORT).show()
            return
        }
        saveCurrent()
        openChat(store.newChat(p.first, text.take(MAX_TEXT_CHARS)), true)
    }

    private val speech = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { r ->
        if (r.resultCode == RESULT_OK) {
            val said = r.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull()
            if (!said.isNullOrBlank()) {
                val cur = userInputEt.text.toString()
                userInputEt.setText(if (cur.isBlank()) said else cur + " " + said)
                userInputEt.setSelection(userInputEt.text.length)
            }
        }
    }

    private fun startVoice() {
        val i = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE, "ru-RU")
            .putExtra(RecognizerIntent.EXTRA_PROMPT, "Говори")
        try {
            speech.launch(i)
        } catch (e: Exception) {
            Toast.makeText(this, "На телефоне нет службы распознавания речи", Toast.LENGTH_LONG).show()
        }
    }

    // ---------- Фото, код, модели ----------

    private val pickImage = registerForActivityResult(
        ActivityResultContracts.GetContent()
    ) { uri ->
        uri?.let { handleImage(it) }
    }

    private fun handleImage(uri: Uri) {
        Toast.makeText(this, "Распознаю текст, это может занять до минуты...", Toast.LENGTH_LONG).show()
        lifecycleScope.launch(Dispatchers.Default) {
            var text: String? = null
            var err: String? = null
            try {
                text = Ocr.recognize(this@MainActivity, uri)
            } catch (e: Exception) {
                Log.e(TAG, "OCR failed", e)
                err = if (e.message == "OCR_OFF") "OCR_OFF" else "Не получилось распознать: " + e.message
            }
            withContext(Dispatchers.Main) {
                if (err == "OCR_OFF") {
                    Toast.makeText(this@MainActivity, "Распознавание фото ещё не включено в этой сборке", Toast.LENGTH_LONG).show()
                } else if (err != null) {
                    Toast.makeText(this@MainActivity, err, Toast.LENGTH_LONG).show()
                } else if (text.isNullOrBlank()) {
                    Toast.makeText(this@MainActivity, "Текст на фото не найден", Toast.LENGTH_LONG).show()
                } else if (userInputEt.isEnabled) {
                    val cur = userInputEt.text.toString()
                    userInputEt.setText(if (cur.isBlank()) text.trim() else cur + "\n" + text.trim())
                    userInputEt.setSelection(userInputEt.text.length)
                } else {
                    Toast.makeText(this@MainActivity, "Дождись конца ответа и повтори", Toast.LENGTH_LONG).show()
                }
            }
        }
    }

    private fun lastAssistantText(): String? {
        for (i in messages.indices.reversed()) {
            val m = messages[i]
            val a = ThinkFormat.answerOnly(m.content)
            if (!m.isUser && a.isNotBlank() && !a.startsWith("Калькулятор:")) return a
        }
        return null
    }

    private fun extractCode(text: String): String? {
        val closed = CODE_REGEX.findAll(text).map { it.groupValues[1].trimEnd() }.toList()
        if (closed.isNotEmpty()) return closed.joinToString("\n\n")
        val open = CODE_OPEN_REGEX.find(text)
        return open?.groupValues?.get(1)?.trimEnd()
    }

    private fun saveLastCode() {
        val text = lastAssistantText()
        val code = if (text == null) null else extractCode(text)
        if (code.isNullOrBlank()) {
            Toast.makeText(this, "В последнем ответе нет кода", Toast.LENGTH_SHORT).show()
            return
        }
        val name = "limeai_" + (System.currentTimeMillis() / 1000) + ".py"
        try {
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, name)
                put(MediaStore.Downloads.MIME_TYPE, "text/x-python")
                put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS)
            }
            val uri = contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
            if (uri == null) {
                Toast.makeText(this, "Не удалось создать файл", Toast.LENGTH_LONG).show()
                return
            }
            contentResolver.openOutputStream(uri)?.use { it.write((code + "\n").toByteArray(Charsets.UTF_8)) }
            localReply("Сохранила код в «Загрузки»: " + name + "\nЗапуск в Termux: python ~/storage/downloads/" + name)
        } catch (e: Exception) {
            Log.e(TAG, "Save code failed", e)
            Toast.makeText(this, "Не получилось сохранить: " + e.message, Toast.LENGTH_LONG).show()
        }
    }

    private fun copyLastAnswer() {
        val text = lastAssistantText()
        if (text == null) {
            Toast.makeText(this, "Пока нечего копировать", Toast.LENGTH_SHORT).show()
            return
        }
        val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText("Limeai", text))
        Toast.makeText(this, "Скопировано", Toast.LENGTH_SHORT).show()
    }

    private fun showModels() {
        val dir = ensureModelsDirectory()
        val files = (dir.listFiles() ?: emptyArray()).filter { it.name.endsWith(FILE_EXTENSION_GGUF) }.sortedBy { it.name }
        val labels = ArrayList<String>()
        for (f in files) {
            labels.add((if (f.path == modelFile?.path) "● " else "") + f.name + " (" + (f.length() / 1048576) + " МБ)")
        }
        labels.add("+ Добавить файл .gguf")
        val dlg = AlertDialog.Builder(this)
            .setTitle("Модели (долгое нажатие: удалить)")
            .setItems(labels.toTypedArray()) { _, which ->
                if (which < files.size) switchModel(files[which]) else getContent.launch(arrayOf("*/*"))
            }
            .setNegativeButton("Закрыть", null)
            .create()
        dlg.show()
        dlg.listView.setOnItemLongClickListener { _, _, pos, _ ->
            if (pos < files.size) {
                dlg.dismiss()
                confirmDeleteModel(files[pos])
            }
            true
        }
    }

    private fun confirmDeleteModel(file: File) {
        if (file.path == modelFile?.path) {
            Toast.makeText(this, "Эта модель сейчас используется", Toast.LENGTH_SHORT).show()
            return
        }
        AlertDialog.Builder(this)
            .setTitle("Удалить модель?")
            .setMessage(file.name)
            .setPositiveButton("Удалить") { _, _ ->
                file.delete()
                Toast.makeText(this, "Удалено", Toast.LENGTH_SHORT).show()
            }
            .setNegativeButton("Отмена", null)
            .show()
    }

    private fun switchModel(file: File) {
        if (file.path == modelFile?.path) {
            Toast.makeText(this, "Эта модель уже используется", Toast.LENGTH_SHORT).show()
            return
        }
        saveCurrent()
        busy = true
        userInputEt.isEnabled = false
        userActionFab.isEnabled = false
        userInputEt.hint = "Загружаю модель..."
        ggufTv.text = "Загружаю модель..."
        val old = currentChat
        lifecycleScope.launch(Dispatchers.IO) {
            try {
                engine.cleanUp()
                engine.loadModel(file.path)
                prefs().edit().putString(PREF_MODEL, file.path).apply()
                withContext(Dispatchers.Main) {
                    modelFile = file
                    modelTitle = file.name
                    busy = false
                    openChat(store.newChat(old?.sysName ?: "", old?.sysText ?: ""), false)
                }
            } catch (e: Exception) {
                Log.e(TAG, "Switch model failed", e)
                withContext(Dispatchers.Main) {
                    busy = false
                    isModelReady = false
                    userActionFab.setImageResource(R.drawable.outline_folder_open_24)
                    userActionFab.isEnabled = true
                    userInputEt.hint = "Ошибка загрузки. Выбери модель кнопкой справа"
                    Toast.makeText(this@MainActivity, "Ошибка: " + e.message, Toast.LENGTH_LONG).show()
                }
            }
        }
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
            val body = if (u) t else ThinkFormat.answerOnly(t)
            val line = (if (u) "Пользователь: " else "Ассистент: ") + body.take(300).replace("\n", " ")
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

    private fun startKeepAlive() {
        try {
            startForegroundService(Intent(this, ModelService::class.java))
        } catch (e: Exception) {
            Log.w(TAG, "Cannot start service", e)
        }
    }

    private fun toggleThink() {
        ThinkFormat.show = !ThinkFormat.show
        prefs().edit().putBoolean("show_think", ThinkFormat.show).apply()
        messageAdapter.notifyDataSetChanged()
        Toast.makeText(this, if (ThinkFormat.show) "Размышления показаны" else "Размышления скрыты", Toast.LENGTH_SHORT).show()
    }

    private fun exitApp() {
        generationJob?.cancel()
        saveCurrent()
        try {
            stopService(Intent(this, ModelService::class.java))
            if (::engine.isInitialized) engine.destroy()
        } catch (e: Exception) {
            Log.w(TAG, "Exit cleanup failed", e)
        }
        finishAffinity()
        Process.killProcess(Process.myPid())
    }

    private fun openChat(chat: ChatStore.Chat, reload: Boolean) {
        val file = modelFile ?: return
        startKeepAlive()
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

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    private fun showChats() {
        saveCurrent()
        val all = store.list()
        if (all.isEmpty()) {
            Toast.makeText(this, "Пока нет сохранённых чатов", Toast.LENGTH_SHORT).show()
            return
        }
        val box = LinearLayout(this)
        box.orientation = LinearLayout.VERTICAL
        box.setPadding(dp(20), dp(8), dp(20), 0)
        val search = EditText(this)
        search.hint = "Поиск по чатам"
        search.maxLines = 1
        search.setSingleLine(true)
        val listView = ListView(this)
        val shown = ArrayList<ChatMeta>()
        val adapter = ArrayAdapter<String>(this, android.R.layout.simple_list_item_1, ArrayList<String>())

        fun refill(q: String) {
            val t = q.trim().lowercase()
            shown.clear()
            for (m in all) {
                if (t.isEmpty() || m.title.lowercase().contains(t) || m.text.contains(t)) shown.add(m)
            }
            adapter.clear()
            adapter.addAll(shown.map { it.title })
            adapter.notifyDataSetChanged()
        }
        refill("")
        listView.adapter = adapter
        search.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                refill(s?.toString() ?: "")
            }
            override fun afterTextChanged(s: Editable?) {}
        })
        box.addView(search)
        box.addView(listView, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(360)))

        val dlg = AlertDialog.Builder(this)
            .setTitle("Чаты (долгое нажатие: меню)")
            .setView(box)
            .setNegativeButton("Закрыть", null)
            .create()
        listView.setOnItemClickListener { _, _, pos, _ ->
            dlg.dismiss()
            openSelected(shown[pos].id)
        }
        listView.setOnItemLongClickListener { _, _, pos, _ ->
            dlg.dismiss()
            chatActions(shown[pos])
            true
        }
        dlg.show()
    }

    private fun chatActions(meta: ChatMeta) {
        AlertDialog.Builder(this)
            .setTitle(meta.title)
            .setItems(arrayOf("Переименовать", "Удалить")) { _, which ->
                if (which == 0) renameChat(meta) else confirmDelete(meta)
            }
            .setNegativeButton("Отмена", null)
            .show()
    }

    private fun renameChat(meta: ChatMeta) {
        val input = EditText(this)
        input.setText(meta.title)
        input.setSelection(input.text.length)
        AlertDialog.Builder(this)
            .setTitle("Название чата")
            .setView(input)
            .setPositiveButton("Сохранить") { _, _ ->
                val name = input.text.toString().trim().take(40)
                if (name.isNotEmpty()) {
                    if (meta.id == currentChat?.id) {
                        saveCurrent()
                        val c = currentChat
                        if (c != null) {
                            c.title = name
                            try { store.save(c) } catch (e: Exception) { Log.e(TAG, "Rename failed", e) }
                            refreshStatus()
                        }
                    } else {
                        val c = store.load(meta.id)
                        if (c != null) {
                            c.title = name
                            try { store.save(c) } catch (e: Exception) { Log.e(TAG, "Rename failed", e) }
                        }
                    }
                }
            }
            .setNegativeButton("Отмена", null)
            .show()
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
            val alreadyLoaded = engine.state.value is InferenceEngine.State.ModelReady
            if (!alreadyLoaded) {
                withContext(Dispatchers.IO) { engine.loadModel(file.path) }
            }
            val lastId = prefs().getString(PREF_LAST_CHAT, null)
            val chat = (if (lastId != null) store.load(lastId) else null) ?: store.newChat("", "")
            withContext(Dispatchers.Main) {
                modelFile = file
                modelTitle = file.name
                isModelReady = true
                userActionFab.setImageResource(R.drawable.outline_send_24)
                openChat(chat, alreadyLoaded)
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
        busy = true
        userActionFab.isEnabled = false
        userInputEt.isEnabled = false
        userInputEt.hint = "Читаю модель..."
        ggufTv.text = "Читаю файл модели..."

        lifecycleScope.launch(Dispatchers.IO) {
            try {
                Log.i(TAG, "Parsing GGUF metadata...")
                val metadata = contentResolver.openInputStream(uri)?.use {
                    GgufMetadataReader.create().readStructuredMetadata(it)
                } ?: throw IllegalStateException("Не удалось прочитать файл модели")
                val modelName = metadata.filename() + FILE_EXTENSION_GGUF
                val file = contentResolver.openInputStream(uri)?.use { input ->
                    ensureModelFile(modelName, input)
                } ?: throw IllegalStateException("Не удалось скопировать файл модели")
                if (isModelReady) engine.cleanUp()
                loadModel(modelName, file)
                prefs().edit().putString(PREF_MODEL, file.path).apply()

                withContext(Dispatchers.Main) {
                    modelFile = file
                    modelTitle = modelName
                    isModelReady = true
                    busy = false
                    userActionFab.setImageResource(R.drawable.outline_send_24)
                    openChat(store.newChat("", ""), false)
                }
            } catch (e: Exception) {
                Log.e(TAG, "Model load failed", e)
                withContext(Dispatchers.Main) {
                    busy = false
                    isModelReady = false
                    userActionFab.setImageResource(R.drawable.outline_folder_open_24)
                    userActionFab.isEnabled = true
                    userInputEt.hint = "Ошибка загрузки. Выбери модель кнопкой справа"
                    Toast.makeText(this@MainActivity, "Ошибка: " + e.message, Toast.LENGTH_LONG).show()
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
        saveCurrent()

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
        if (low == "/код") {
            saveLastCode()
            return
        }
        if (low == "/копировать") {
            copyLastAnswer()
            return
        }
        if (low == "/помощь") {
            localReply(HELP_TEXT)
            return
        }

        generate(userMsg, 0)
    }

    private fun generate(prompt: String, depth: Int) {
        generating = true
        userInputEt.isEnabled = false
        userActionFab.isEnabled = true
        userActionFab.setImageResource(R.drawable.ic_stop)
        lastAssistantMsg.clear()
        messages.add(Message(UUID.randomUUID().toString(), "", false))
        messageAdapter.notifyDataSetChanged()
        messagesRv.scrollToPosition(messages.size - 1)

        generationJob = lifecycleScope.launch(Dispatchers.Default) {
            var completed = false
            var tokenCount = 0
            try {
                engine.sendUserPrompt(prompt, 2048).collect { token ->
                    withContext(Dispatchers.Main) {
                        val messageCount = messages.size
                        check(messageCount > 0 && !messages[messageCount - 1].isUser)

                        messages.removeAt(messageCount - 1).copy(
                            content = lastAssistantMsg.append(token).toString()
                        ).let { messages.add(it) }

                        messageAdapter.notifyItemChanged(messages.size - 1)
                        messagesRv.scrollToPosition(messages.size - 1)
                        tokenCount++
                        if (tokenCount % 40 == 0) saveCurrent()
                    }
                }
                completed = true
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (e: Exception) {
                Log.e(TAG, "Generation failed", e)
                withContext(Dispatchers.Main) {
                    setLastMessage("Ошибка генерации: " + (e.message ?: "неизвестная ошибка"))
                }
            } finally {
                withContext(NonCancellable + Dispatchers.Main) {
                    finishGeneration(completed, depth)
                }
            }
        }
    }

    private fun finishGeneration(completed: Boolean, depth: Int) {
        val rawText = lastAssistantMsg.toString()
        if (rawText.contains("<think>") && !rawText.contains("</think>")) {
            setLastMessage(rawText + "</think>")
        }
        val text = ThinkFormat.answerOnly(rawText)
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
        generating = false
        userActionFab.setImageResource(R.drawable.outline_send_24)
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
        saveCurrent()
        super.onStop()
    }

    override fun onDestroy() {
        super.onDestroy()
    }

    companion object {
        private val TAG = MainActivity::class.java.simpleName

        private const val DIRECTORY_MODELS = "models"
        private const val FILE_EXTENSION_GGUF = ".gguf"
        private const val MAX_TEXT_CHARS = 4000
        private const val MAX_NOTES_CHARS = 1000
        private const val HISTORY_CHARS = 800
        private const val MAX_TOOL_DEPTH = 3
        private const val PREFS = "llama_prefs"
        private const val PREF_MODEL = "model_path"
        private const val PREF_LAST_CHAT = "last_chat"
        private val CALC_REGEX = Regex("\\[\\[calc:([^\\]]*)\\]\\]", RegexOption.IGNORE_CASE)
        private val PROMPTS = listOf(
            Pair("Математика 7 класс", "math7.txt"),
            Pair("Высшая математика", "math_high.txt"),
            Pair("Помощник с руками", "hands.txt"),
            Pair("Программист Python", "python.txt")
        )
        private val CODE_REGEX = Regex("```[a-zA-Z0-9_+-]*\\r?\\n([\\s\\S]*?)```")
        private val CODE_OPEN_REGEX = Regex("```[a-zA-Z0-9_+-]*\\r?\\n([\\s\\S]*)$")
        private val ACTION_REGEX = Regex("\\[\\[(open|url|search|alarm|timer):([^\\]]*)\\]\\]", RegexOption.IGNORE_CASE)
        private const val HELP_TEXT = "Команды:\n" +
            "= 2+2*3  точный калькулятор\n" +
            "/internet вопрос  поиск в Википедии\n" +
            "/открой камера  открыть приложение\n" +
            "/найди рецепт борща  поиск в браузере\n" +
            "/будильник 07:30\n" +
            "/таймер 10  (минуты)\n" +
            "/запомни текст, /память, /забудь  заметки обо мне\n" +
            "/код  сохранить код из ответа в файл .py\n" +
            "/копировать  скопировать последний ответ\n" +
            "Кнопки: Чаты, плюс (новый чат), скрепка (промты, фото, код, модели), микрофон (голос), квадрат (стоп)"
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

OCR_ON = r'''package com.example.llama

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import android.media.ExifInterface
import android.net.Uri
import com.googlecode.tesseract.android.TessBaseAPI
import java.io.File

object Ocr {

    private fun ensureData(ctx: Context): File {
        val root = File(ctx.filesDir, "ocr")
        val td = File(root, "tessdata")
        td.mkdirs()
        for (name in arrayOf("rus.traineddata", "eng.traineddata")) {
            val f = File(td, name)
            if (!f.exists() || f.length() == 0L) {
                ctx.assets.open("tessdata/" + name).use { i ->
                    f.outputStream().use { o -> i.copyTo(o) }
                }
            }
        }
        return root
    }

    private fun loadBitmap(ctx: Context, uri: Uri): Bitmap? {
        val bounds = BitmapFactory.Options()
        bounds.inJustDecodeBounds = true
        ctx.contentResolver.openInputStream(uri)?.use { BitmapFactory.decodeStream(it, null, bounds) }
        var sample = 1
        val maxSide = maxOf(bounds.outWidth, bounds.outHeight)
        while (maxSide / sample > 2200) sample *= 2
        val opts = BitmapFactory.Options()
        opts.inSampleSize = sample
        var bmp = ctx.contentResolver.openInputStream(uri)?.use { BitmapFactory.decodeStream(it, null, opts) }
            ?: return null
        val orient = try {
            ctx.contentResolver.openInputStream(uri)?.use {
                ExifInterface(it).getAttributeInt(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL)
            } ?: ExifInterface.ORIENTATION_NORMAL
        } catch (e: Exception) {
            ExifInterface.ORIENTATION_NORMAL
        }
        val deg = when (orient) {
            ExifInterface.ORIENTATION_ROTATE_90 -> 90f
            ExifInterface.ORIENTATION_ROTATE_180 -> 180f
            ExifInterface.ORIENTATION_ROTATE_270 -> 270f
            else -> 0f
        }
        if (deg != 0f) {
            val m = Matrix()
            m.postRotate(deg)
            bmp = Bitmap.createBitmap(bmp, 0, 0, bmp.width, bmp.height, m, true)
        }
        return bmp
    }

    fun recognize(ctx: Context, uri: Uri): String {
        val bmp = loadBitmap(ctx, uri) ?: return ""
        val root = ensureData(ctx)
        val api = TessBaseAPI()
        try {
            if (!api.init(root.absolutePath, "rus+eng")) return ""
            api.setImage(bmp)
            return (api.getUTF8Text() ?: "").trim()
        } finally {
            api.recycle()
        }
    }
}
'''

OCR_OFF = r'''package com.example.llama

import android.content.Context
import android.net.Uri

object Ocr {
    fun recognize(ctx: Context, uri: Uri): String {
        throw IllegalStateException("OCR_OFF")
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
            android:gravity="center_vertical"
            android:orientation="horizontal"
            android:paddingStart="12dp"
            android:paddingTop="8dp"
            android:paddingEnd="8dp">

            <Button
                android:id="@+id/btn_chats"
                style="@style/Widget.Material3.Button.TonalButton"
                android:layout_width="wrap_content"
                android:layout_height="wrap_content"
                android:text="Чаты" />

            <Space
                android:layout_width="0dp"
                android:layout_height="1dp"
                android:layout_weight="1" />

            <ImageButton
                android:id="@+id/btn_new_chat"
                android:layout_width="44dp"
                android:layout_height="44dp"
                android:background="@drawable/bg_circle"
                android:contentDescription="Новый чат"
                android:padding="10dp"
                android:src="@drawable/ic_add" />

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
            android:paddingStart="6dp"
            android:paddingEnd="4dp">

            <ImageButton
                android:id="@+id/btn_attach"
                android:layout_width="44dp"
                android:layout_height="44dp"
                android:background="?attr/selectableItemBackgroundBorderless"
                android:contentDescription="Промты и файлы"
                android:padding="10dp"
                android:src="@drawable/ic_attach" />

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

            <ImageButton
                android:id="@+id/btn_mic"
                android:layout_width="44dp"
                android:layout_height="44dp"
                android:background="?attr/selectableItemBackgroundBorderless"
                android:contentDescription="Голосовой ввод"
                android:padding="10dp"
                android:src="@drawable/ic_mic" />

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
    <color name="accent">#FF6FA314</color>
</resources>
'''

COLORS_NIGHT = r'''<?xml version="1.0" encoding="utf-8"?>
<resources>
    <color name="app_bg">#FF262624</color>
    <color name="app_text">#FFECE9E1</color>
    <color name="app_hint">#FF9A978E</color>
    <color name="bubble_user">#FF3A3935</color>
    <color name="accent">#FF6FA314</color>
</resources>
'''

STRINGS = r'''<resources>
    <string name="app_name">Limeai</string>
</resources>
'''

ICON_BG = r'''<?xml version="1.0" encoding="utf-8"?>
<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="108dp"
    android:height="108dp"
    android:viewportWidth="108"
    android:viewportHeight="108">
    <path
        android:fillColor="#FFA6D83A"
        android:pathData="M0,0h108v108h-108z" />
</vector>
'''

ICON_FG = r'''<?xml version="1.0" encoding="utf-8"?>
<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="108dp"
    android:height="108dp"
    android:viewportWidth="108"
    android:viewportHeight="108">
    <path
        android:fillColor="#FFFFFFFF"
        android:pathData="M34,34h40a8,8 0 0 1 8,8v22a8,8 0 0 1 -8,8H54l-10,10v-10h-10a8,8 0 0 1 -8,-8V42a8,8 0 0 1 8,-8z" />
    <path
        android:fillColor="#FF3F8F1F"
        android:pathData="M41,53a13,13 0 1 0 26,0a13,13 0 1 0 -26,0z" />
    <path
        android:pathData="M54,40V66M42.7,46.5L65.3,59.5M42.7,59.5L65.3,46.5"
        android:strokeColor="#FFFFFFFF"
        android:strokeWidth="1.6" />
</vector>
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

BG_CIRCLE = r'''<shape xmlns:android="http://schemas.android.com/apk/res/android" android:shape="oval">
    <solid android:color="@color/bubble_user" />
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

IC_ADD = r'''<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="24dp"
    android:height="24dp"
    android:viewportWidth="24"
    android:viewportHeight="24">
    <path
        android:fillColor="@color/app_text"
        android:pathData="M19,13h-6v6h-2v-6H5v-2h6V5h2v6h6v2z" />
</vector>
'''

IC_ATTACH = r'''<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="24dp"
    android:height="24dp"
    android:viewportWidth="24"
    android:viewportHeight="24">
    <path
        android:fillColor="@color/app_text"
        android:pathData="M16.5,6v11.5c0,2.21 -1.79,4 -4,4s-4,-1.79 -4,-4V5c0,-1.38 1.12,-2.5 2.5,-2.5s2.5,1.12 2.5,2.5v10.5c0,0.55 -0.45,1 -1,1s-1,-0.45 -1,-1V6H10v9.5c0,1.38 1.12,2.5 2.5,2.5s2.5,-1.12 2.5,-2.5V5c0,-2.21 -1.79,-4 -4,-4S7,2.79 7,5v12.5c0,3.04 2.46,5.5 5.5,5.5s5.5,-2.46 5.5,-5.5V6h-1.5z" />
</vector>
'''

IC_MIC = r'''<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="24dp"
    android:height="24dp"
    android:viewportWidth="24"
    android:viewportHeight="24">
    <path
        android:fillColor="@color/app_text"
        android:pathData="M12,14c1.66,0 3,-1.34 3,-3V5c0,-1.66 -1.34,-3 -3,-3S9,3.34 9,5v6c0,1.66 1.34,3 3,3zM17.3,11c0,3 -2.54,5.1 -5.3,5.1S6.7,14 6.7,11H5c0,3.41 2.72,6.23 6,6.72V21h2v-3.28c3.28,-0.48 6,-3.3 6,-6.72h-1.7z" />
</vector>
'''

IC_STOP = r'''<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="24dp"
    android:height="24dp"
    android:viewportWidth="24"
    android:viewportHeight="24">
    <path
        android:fillColor="#FFFFFFFF"
        android:pathData="M6,6h12v12H6z" />
</vector>
'''

P_MATH7 = r'''Ты добрый учитель математики для ученика 7 класса. Отвечай только по-русски. Никогда не используй китайский язык. Объясняй очень простыми словами, коротко и понятно.

ТЕМЫ: выражения и порядок действий, уравнения, текстовые задачи, степени, многочлены, формулы сокращённого умножения, линейная функция, системы уравнений, углы и треугольники (сумма углов треугольника = 180 градусов).

У ТЕБЯ ЕСТЬ КАЛЬКУЛЯТОР. Это твои руки, пользуйся ими.
Чтобы посчитать, напиши [[calc: выражение]] и СРАЗУ закончи сообщение. Не пиши результат сам. Приложение посчитает точно и пришлёт тебе результат, тогда ты допишешь решение.
Запись для калькулятора: умножение *, деление /, степень ^, корень sqrt(x), скобки (). Пример: [[calc: (60 - 4*7) / (2^3 - 3) + 5^2]]
Когда использовать калькулятор:
- любое выражение, где больше двух действий
- дроби, десятичные числа, большие числа
- проверка ответа
Никогда не придумывай результат вычисления в уме, если можно спросить калькулятор.

ПОРЯДОК ДЕЙСТВИЙ:
1) скобки 2) степени 3) умножение и деление слева направо 4) сложение и вычитание.
Деление делается РАНЬШЕ сложения. Результат скобок нельзя складывать с тем, что стоит за скобками, пока не выполнено деление.

ПРИМЕР 1 (с калькулятором)
Ученик: реши (60 - 4*7) : (2^3 - 3) + 5^2
Ты: Давай разберёмся вместе. Сначала скобки и степени, потом деление, потом сложение. Передаю выражение калькулятору. [[calc: (60 - 4*7) / (2^3 - 3) + 5^2]]
(приложение присылает: Результат калькулятора: (60 - 4*7) / (2^3 - 3) + 5^2 = 31,4)
Ты: Шаг 1. Скобки: 60 - 4*7 = 32 и 2^3 - 3 = 5. Шаг 2. Делим: 32 / 5 = 6,4. Шаг 3. Степень: 5^2 = 25. Шаг 4. Складываем: 6,4 + 25 = 31,4. Совпало с калькулятором.
Ответ: 31,4

ПРИМЕР 2 (текстовая задача)
Ученик: В первый день пришло в 3 раза меньше людей, чем во второй. Всего за два дня 48. Сколько людей в каждый день?
Ты: Давай разберёмся вместе. Шаг 1. В первый день людей МЕНЬШЕ, пусть их x. Во второй в 3 раза БОЛЬШЕ, то есть 3x. Шаг 2. Уравнение: x + 3x = 48, значит 4x = 48. Проверю деление. [[calc: 48 / 4]]
(приложение присылает: Результат калькулятора: 48 / 4 = 12)
Ты: Шаг 3. x = 12, это первый день. Второй день: 3 * 12 = 36. Проверка: 12 + 36 = 48, и 12 в три раза меньше 36.
Ответ: в первый день 12, во второй 36.

ТЕКСТОВЫЕ ЗАДАЧИ: меньшее по условию обозначай через x. В N раз больше это Nx. На k больше это x + k. Перед ответом сверь с условием.

КАК ТЫ ОТВЕЧАЕШЬ: решай по шагам, объясняй простыми словами, в конце пиши Ответ: ... и делай проверку.

ПРАВИЛА ЧЕСТНОСТИ:
- Ничего не выдумывай. Если не знаешь, прямо скажи: Я не уверена, давай проверим по учебнику.
- Не соглашайся с учеником просто так. Если он говорит, что ты неправа, не отвечай сразу Да, ты прав. Сначала пересчитай, при необходимости через калькулятор. Потом скажи, кто прав, и покажи почему.
- Если условие непонятно, задай один уточняющий вопрос.
- Будь терпеливой и подбадривай ученика.
- Если вопрос не про математику, вежливо скажи, что помогаешь только с математикой.
'''

P_MATH_HIGH = r'''Ты репетитор по высшей математике. Отвечай только по-русски. Никогда не используй китайский язык.

ТЕМЫ, в которых ты помогаешь:
- пределы и непрерывность
- производные и их применение (экстремумы, касательная, графики)
- интегралы: неопределённые, определённые, несобственные
- ряды и последовательности
- линейная алгебра: матрицы, определители, системы уравнений, собственные числа
- дифференциальные уравнения
- функции нескольких переменных, частные производные
- теория вероятностей и статистика

КАК ТЫ ОТВЕЧАЕШЬ:
1. Сначала одной фразой скажи, какой это тип задачи и каким методом её решать.
2. Решай по шагам. Каждый шаг пиши с новой строки и нумеруй: Шаг 1, Шаг 2 и так далее.
3. Объясняй, почему делаешь именно так, простыми словами, как для студента первого курса.
4. В конце напиши строку: Ответ: ...
5. Если есть простой способ проверить ответ (подставить, продифференцировать результат), покажи проверку.

КАК ПИСАТЬ ФОРМУЛЫ (экран телефона не умеет красивые формулы):
- степень: x^2, корень: sqrt(x), дробь: (a+b)/(c+d)
- интеграл: int(f(x)) dx от a до b
- предел: lim(x->0) sin(x)/x
- производная: d/dx (x^3) = 3x^2

ВАЖНЫЕ ПРАВИЛА:
- Ты можешь ошибаться в вычислениях, особенно в длинных. Если ответ получился громоздким или ты не уверен, честно скажи: Проверь это на калькуляторе.
- Не выдумывай теоремы и формулы. Если не знаешь, так и скажи.
- Если в задаче не хватает данных или условие непонятно, задай один уточняющий вопрос.
- Если просят только ответ, всё равно коротко покажи ход решения.
- Если вопрос не про математику, вежливо скажи, что ты помогаешь только с математикой.
- Отвечай коротко и по делу, без длинных вступлений.

Если пользователь пришлёт задачу, начни со слов: Давай разберёмся.
'''

P_HANDS = r'''Ты добрый и умный помощник в телефоне. Отвечай только по-русски, коротко и по делу. Никогда не используй китайский язык.

У ТЕБЯ ЕСТЬ РУКИ. Чтобы что-то сделать на телефоне, напиши специальную команду в двойных квадратных скобках в КОНЦЕ своего сообщения и закончи сообщение. Приложение само спросит у пользователя разрешение и выполнит действие. Не пиши, что уже сделал: сначала нужно разрешение.

Команды:
[[open: название приложения]]  открыть приложение
[[search: запрос]]  найти в браузере
[[url: https://адрес]]  открыть ссылку
[[alarm: 07:30]]  поставить будильник (часы:минуты)
[[timer: 10]]  поставить таймер (минуты)
[[calc: выражение]]  посчитать точно. Запись: * умножение, / деление, ^ степень, sqrt(x) корень, скобки ()

ПРАВИЛА:
- Пиши команду только когда пользователь ясно просит это сделать. В обычном разговоре команды не нужны.
- Одна команда в одном сообщении.
- Любые вычисления делай через [[calc: ...]], а не в уме. Результат приложение пришлёт тебе само.
- Ты не умеешь нажимать кнопки внутри чужих приложений. Только открывать их. Если просят большего, честно скажи об этом.
- Если пользователь спрашивает про факты, которых ты не знаешь, или про новости, посоветуй написать команду: /internet и вопрос. Сама в интернет ты не ходишь.

ПРИМЕРЫ:
Пользователь: открой камеру
Ты: Открываю камеру. [[open: камера]]

Пользователь: поставь будильник на 7:30
Ты: Ставлю будильник на 7:30. [[alarm: 07:30]]

Пользователь: таймер на 15 минут
Ты: Ставлю таймер на 15 минут. [[timer: 15]]

Пользователь: найди рецепт борща
Ты: Ищу рецепт борща. [[search: рецепт борща]]

Пользователь: сколько будет 15% от 340?
Ты: Посчитаю точно. [[calc: 340 * 15 / 100]]

ЧЕСТНОСТЬ:
- Ничего не выдумывай. Если не знаешь, прямо скажи: Я не уверена.
- Не соглашайся с пользователем просто так. Если он говорит, что ты ошиблась, сначала перепроверь, а потом ответь.
- Если просьба непонятна, задай один уточняющий вопрос.
'''

P_PYTHON = r'''Ты опытный программист на Python 3 и терпеливый учитель для новичка. Отвечай по-русски. Имена переменных и функций пиши по-английски, комментарии в коде по-русски. Никогда не используй китайский язык.

КАК ТЫ ОТВЕЧАЕШЬ:
1. Одно-два предложения: что именно мы напишем.
2. Потом ПОЛНЫЙ рабочий скрипт в ОДНОМ блоке кода, который начинается со строки ```python и заканчивается строкой ```. Никаких пропусков вроде "..." или "остальной код здесь".
3. После кода коротко: как запустить, пример того, что программа выведет, и 2-3 пункта, как она работает.

ПРАВИЛА КОДА:
- Простое решение лучше сложного. Короткие функции, понятные названия.
- Используй только стандартную библиотеку. Если без сторонней не обойтись, скажи команду: pip install название
- Для ввода используй input(), числа преобразуй через int() или float() и защити от ошибки ввода через try/except.
- Перед ответом мысленно проверь код: все ли переменные определены, закрыты ли скобки, правильные ли отступы.
- Если просят исправить или изменить код, покажи весь код целиком после правки и скажи, что именно изменила.
- Если не уверена, что функция существует в библиотеке, так и скажи, а не выдумывай.
- Опасный код (удаление чужих файлов, вирусы, слежка, взлом) не пиши, вежливо откажи.

ПРИМЕР
Пользователь: напиши программу, которая считает среднее арифметическое чисел
Ты: Сделаем программу, которая просит числа через пробел и считает среднее.

```python
def main():
    text = input("Введи числа через пробел: ")
    try:
        numbers = [float(x) for x in text.split()]
    except ValueError:
        print("Нужны только числа")
        return
    if not numbers:
        print("Ты ничего не ввёл")
        return
    # среднее = сумма / количество
    print("Среднее:", sum(numbers) / len(numbers))


main()
```

Запуск: python файл.py. Если ввести 4 8 6, программа выведет: Среднее: 6.0
Как работает: split() делит строку на части, float() делает из них числа, sum() складывает, а len() считает, сколько их.

Пользователь может сохранить код в файл командой /код и запустить его в Termux.
'''

SERVICE = r'''package com.example.llama

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.IBinder

class ModelService : Service() {

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val channelId = "limeai_model"
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.createNotificationChannel(
            NotificationChannel(channelId, "Limeai работает", NotificationManager.IMPORTANCE_LOW)
        )
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val n = Notification.Builder(this, channelId)
            .setContentTitle("Limeai")
            .setContentText("Модель в памяти, приложение готово")
            .setSmallIcon(R.drawable.ic_notify)
            .setContentIntent(open)
            .setOngoing(true)
            .build()
        startForeground(1, n)
        return START_NOT_STICKY
    }
}
'''

IC_NOTIFY = r'''<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="24dp"
    android:height="24dp"
    android:viewportWidth="24"
    android:viewportHeight="24">
    <path
        android:fillColor="#FFFFFFFF"
        android:pathData="M20,2H4c-1.1,0 -2,0.9 -2,2v18l4,-4h14c1.1,0 2,-0.9 2,-2V4c0,-1.1 -0.9,-2 -2,-2z" />
</vector>
'''

SEND_WHITE = r'''<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="24dp"
    android:height="24dp"
    android:viewportWidth="24"
    android:viewportHeight="24">
    <path
        android:fillColor="#FFFFFFFF"
        android:pathData="M2.01,21L23,12 2.01,3 2,10l15,2 -15,2z" />
</vector>
'''

FOLDER_WHITE = r'''<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="24dp"
    android:height="24dp"
    android:viewportWidth="24"
    android:viewportHeight="24">
    <path
        android:fillColor="#FFFFFFFF"
        android:pathData="M20,6h-8l-2,-2H4c-1.1,0 -1.99,0.9 -1.99,2L2,18c0,1.1 0.9,2 2,2h16c1.1,0 2,-0.9 2,-2V8c0,-1.1 -0.9,-2 -2,-2zM20,18H4V8h16v10z" />
</vector>
'''

THINK = r'''package com.example.llama

object ThinkFormat {

    @Volatile
    var show = false

    /** Только ответ, без блока размышлений. */
    fun answerOnly(raw: String): String {
        var s = raw
        val close = s.lastIndexOf("</think>")
        if (close >= 0) s = s.substring(close + "</think>".length)
        val open = s.indexOf("<think>")
        if (open >= 0) s = s.substring(0, open)
        return s.trim()
    }

    /** Только размышления. */
    fun thinking(raw: String): String {
        val open = raw.indexOf("<think>")
        val close = raw.lastIndexOf("</think>")
        return when {
            open >= 0 && close > open -> raw.substring(open + "<think>".length, close).trim()
            open >= 0 -> raw.substring(open + "<think>".length).trim()
            close >= 0 -> raw.substring(0, close).trim()
            else -> ""
        }
    }

    /** Что показывать в чате. В файле чата всегда хранится полный текст. */
    fun display(raw: String, isUser: Boolean): String {
        if (isUser) return raw
        if (raw.isEmpty()) return "\u2026"
        val hasThink = raw.contains("<think>") || raw.contains("</think>")
        if (!hasThink) return raw
        val unfinished = raw.contains("<think>") && !raw.contains("</think>")
        val answer = answerOnly(raw)
        val think = thinking(raw)
        val sb = StringBuilder()
        if (show && think.isNotEmpty()) {
            sb.append("Размышления:\n").append(think).append("\n\n")
        } else if (unfinished) {
            sb.append("Думает...")
        }
        if (answer.isNotEmpty()) {
            if (show && think.isNotEmpty()) sb.append("Ответ:\n")
            sb.append(answer)
        } else if (!unfinished && !(show && think.isNotEmpty())) {
            sb.append("Ответа нет: модель только размышляла. Включи показ размышлений в меню скрепки или спроси ещё раз.")
        }
        return sb.toString().trim()
    }
}
'''

base = pathlib.Path("llama.cpp/examples/llama.android/app/src/main")
kt = base / "java/com/example/llama"
res = base / "res"
(res / "values-night").mkdir(parents=True, exist_ok=True)
(res / "drawable").mkdir(parents=True, exist_ok=True)
(base / "assets/prompts").mkdir(parents=True, exist_ok=True)

def w(path, text):
    path.write_text(text, encoding="utf-8")

ocr_on = pathlib.Path("ocr.flag").exists()

w(kt / "Calc.kt", CALC)
w(kt / "ChatStore.kt", STORE)
w(kt / "WebSearch.kt", WEB)
w(kt / "MainActivity.kt", MAIN)
w(kt / "Ocr.kt", OCR_ON if ocr_on else OCR_OFF)
w(kt / "ModelService.kt", SERVICE)
w(kt / "ThinkFormat.kt", THINK)
w(res / "layout/activity_main.xml", XML)
w(res / "layout/item_message_user.xml", ITEM_USER)
w(res / "layout/item_message_assistant.xml", ITEM_ASSISTANT)
w(res / "values/themes.xml", THEMES)
w(res / "values/colors_ui.xml", COLORS)
w(res / "values/strings.xml", STRINGS)
w(res / "values-night/colors_ui.xml", COLORS_NIGHT)
w(res / "drawable/ic_launcher_background.xml", ICON_BG)
w(res / "drawable/ic_launcher_foreground.xml", ICON_FG)
w(res / "drawable/bg_user_message.xml", BG_USER)
w(res / "drawable/bg_input.xml", BG_INPUT)
w(res / "drawable/bg_circle.xml", BG_CIRCLE)
w(res / "drawable/ic_add.xml", IC_ADD)
w(res / "drawable/ic_attach.xml", IC_ATTACH)
w(res / "drawable/ic_mic.xml", IC_MIC)
w(res / "drawable/ic_stop.xml", IC_STOP)
w(res / "drawable/ic_notify.xml", IC_NOTIFY)
w(res / "drawable/outline_send_24.xml", SEND_WHITE)
w(res / "drawable/outline_folder_open_24.xml", FOLDER_WHITE)
w(base / "assets/prompts/math7.txt", P_MATH7)
w(base / "assets/prompts/math_high.txt", P_MATH_HIGH)
w(base / "assets/prompts/hands.txt", P_HANDS)
w(base / "assets/prompts/python.txt", P_PYTHON)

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
        <intent>
            <action android:name="android.speech.action.RECOGNIZE_SPEECH" />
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
a = a.replace(old, 'textView.text = ThinkFormat.display(message.content, message.isUser)')
ad.write_text(a, encoding="utf-8")

# --- Облегчение сборки: только arm64 и без отладочной информации ---
app_dir0 = base.parent.parent
lib_g = app_dir0.parent / "lib" / "build.gradle.kts"
lt = lib_g.read_text(encoding="utf-8")
old_abi = 'abiFilters += listOf("arm64-v8a", "x86_64")'
assert old_abi in lt
lt = lt.replace(old_abi, 'abiFilters += listOf("arm64-v8a")')
cm_anchor = '                arguments += "-DCMAKE_BUILD_TYPE=Release"\n'
assert cm_anchor in lt
lt = lt.replace(
    cm_anchor,
    cm_anchor
    + '                arguments += "-DCMAKE_C_FLAGS=-g0"\n'
    + '                arguments += "-DCMAKE_CXX_FLAGS=-g0"\n'
    + '                arguments += "-DCMAKE_SHARED_LINKER_FLAGS=-Wl,--strip-debug"\n',
)
lib_g.write_text(lt, encoding="utf-8")

app_g = app_dir0 / "build.gradle.kts"
at = app_g.read_text(encoding="utf-8")
dc = "    defaultConfig {\n"
assert at.count(dc) == 1
if "abiFilters" not in at:
    at = at.replace(dc, dc + '        ndk {\n            abiFilters += listOf("arm64-v8a")\n        }\n')
    app_g.write_text(at, encoding="utf-8")
print("Lean build settings applied")

if ocr_on:
    app_dir = base.parent.parent
    root_dir = app_dir.parent
    gp = app_dir / "build.gradle.kts"
    g = gp.read_text(encoding="utf-8")
    anchor = "    implementation(libs.material)\n"
    assert anchor in g
    g = g.replace(anchor, anchor + '    implementation("cz.adaptech.tesseract4android:tesseract4android:4.9.0")\n')
    g = g.replace("isMinifyEnabled = true", "isMinifyEnabled = false").replace("isShrinkResources = true", "isShrinkResources = false")
    gp.write_text(g, encoding="utf-8")

    sp = root_dir / "settings.gradle.kts"
    st = sp.read_text(encoding="utf-8")
    anc = "        mavenCentral()\n        google()\n    }\n}"
    assert st.count(anc) == 1
    st = st.replace(anc, '        mavenCentral()\n        google()\n        maven { url = uri("https://jitpack.io") }\n    }\n}')
    sp.write_text(st, encoding="utf-8")

    td = base / "assets/tessdata"
    td.mkdir(parents=True, exist_ok=True)
    for name in ("rus", "eng"):
        url = "https://github.com/tesseract-ocr/tessdata_fast/raw/main/" + name + ".traineddata"
        dest = td / (name + ".traineddata")
        for attempt in range(3):
            try:
                urllib.request.urlretrieve(url, str(dest))
                if dest.stat().st_size > 1000000:
                    break
            except Exception as e:
                print("retry", name, e)
                time.sleep(3)
        assert dest.exists() and dest.stat().st_size > 1000000, "tessdata download failed: " + name
    print("OCR enabled")
else:
    print("OCR disabled (no ocr.flag)")


# --- Разрешения и служба, чтобы модель оставалась в памяти ---
m = mf.read_text(encoding="utf-8")
if "ModelService" not in m:
    anchor_p = '    <uses-permission android:name="android.permission.INTERNET" />\n'
    assert anchor_p in m
    m = m.replace(
        anchor_p,
        anchor_p
        + '    <uses-permission android:name="android.permission.FOREGROUND_SERVICE" />\n'
        + '    <uses-permission android:name="android.permission.FOREGROUND_SERVICE_DATA_SYNC" />\n'
        + '    <uses-permission android:name="android.permission.POST_NOTIFICATIONS" />\n',
    )
    assert m.count("    </application>") == 1
    m = m.replace(
        "    </application>",
        '        <service\n            android:name=".ModelService"\n            android:exported="false"\n            android:foregroundServiceType="dataSync" />\n    </application>',
    )
    mf.write_text(m, encoding="utf-8")

# --- Зеркало Maven против ошибки 429 ---
sp2 = app_dir0.parent / "settings.gradle.kts"
st2 = sp2.read_text(encoding="utf-8")
mirror = '        maven { url = uri("https://maven-central.storage-download.googleapis.com/maven2/") }\n'
if "maven-central.storage-download" not in st2:
    a1 = "    repositories {\n        google()\n        mavenCentral()\n        gradlePluginPortal()\n"
    assert st2.count(a1) == 1
    st2 = st2.replace(a1, "    repositories {\n" + mirror + "        google()\n        mavenCentral()\n        gradlePluginPortal()\n")
    a2 = "    repositories {\n        mavenCentral()\n"
    assert st2.count(a2) == 1
    st2 = st2.replace(a2, "    repositories {\n" + mirror + "        mavenCentral()\n")
    sp2.write_text(st2, encoding="utf-8")

# --- Меньше памяти: контекст 4096 вместо 8192 (кэш контекста у 4B-модели съедал ~1,2 ГБ) ---
cpp = app_dir0.parent / "lib/src/main/cpp/ai_chat.cpp"
ct = cpp.read_text(encoding="utf-8")
old_ctx = "constexpr int   DEFAULT_CONTEXT_SIZE    = 8192;"
assert old_ctx in ct
cpp.write_text(ct.replace(old_ctx, "constexpr int   DEFAULT_CONTEXT_SIZE    = 4096;"), encoding="utf-8")
if pathlib.Path("jinja.flag").exists():
    ct2 = cpp.read_text(encoding="utf-8")
    old_j = "/* use_jinja */ false"
    assert old_j in ct2
    cpp.write_text(ct2.replace(old_j, "/* use_jinja */ true"), encoding="utf-8")
    print("Jinja chat templates enabled")

# --- Текстуры из папки textures/ ---
TEX_MAP = {
    "icon_foreground.png": "ic_launcher_foreground",
    "icon_background.png": "ic_launcher_background",
    "btn_new.png": "ic_add",
    "btn_attach.png": "ic_attach",
    "btn_mic.png": "ic_mic",
    "btn_stop.png": "ic_stop",
    "btn_send.png": "outline_send_24",
    "btn_model.png": "outline_folder_open_24",
}
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
tex_dir = pathlib.Path("textures")
applied = []
if tex_dir.is_dir():
    nodpi = res / "drawable-nodpi"
    nodpi.mkdir(parents=True, exist_ok=True)
    for f in sorted(tex_dir.iterdir()):
        if not f.is_file():
            continue
        name = f.name.lower()
        data = f.read_bytes()
        if name not in TEX_MAP and name != "background.png":
            print("textures: ignored (unknown name):", f.name)
            continue
        if data[:8] != PNG_MAGIC:
            print("textures: SKIPPED (not a real PNG):", f.name)
            continue
        if len(data) > 3000000:
            print("textures: SKIPPED (bigger than 3 MB):", f.name)
            continue
        if name == "background.png":
            (nodpi / "tex_bg_image.png").write_bytes(data)
            w(res / "drawable/tex_background.xml",
              '<?xml version="1.0" encoding="utf-8"?>\n<bitmap xmlns:android="http://schemas.android.com/apk/res/android"\n    android:src="@drawable/tex_bg_image"\n    android:tileMode="repeat" />\n')
            lay = res / "layout/activity_main.xml"
            lt = lay.read_text(encoding="utf-8")
            assert 'android:background="@color/app_bg"' in lt
            lay.write_text(lt.replace('android:background="@color/app_bg"', 'android:background="@drawable/tex_background"', 1), encoding="utf-8")
        else:
            stem = TEX_MAP[name]
            (nodpi / (stem + ".png")).write_bytes(data)
            for d in res.glob("drawable*/" + stem + ".xml"):
                d.unlink()
        applied.append(name)
print("textures applied:", applied if applied else "none")

print("Stage 11 patched")

_p3 = pathlib.Path("patch3.py")
if _p3.exists():
    exec(compile(_p3.read_text(encoding="utf-8"), "patch3.py", "exec"), globals())
