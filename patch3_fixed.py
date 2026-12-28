# Патч 3: уроки (обучение подсказками) и робот (запись и повтор нажатий).
# Запускается из patch2.py. Робот включается файлом macro.flag.

MAIN7 = r'''package com.example.llama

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
    private lateinit var lessons: LessonStore
    private var namingShown = false
    private var agentTask: String? = null
    private var agentSteps = 0
    private var engineDirty = false
    private var prepared = false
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
        lessons = LessonStore(File(filesDir, "lessons.json"))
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

        val lastIdEarly = prefs().getString(PREF_LAST_CHAT, null)
        showChat((if (lastIdEarly != null) store.load(lastIdEarly) else null) ?: store.newChat("", ""))
        if (prefs().getString(PREF_MODEL, null) != null) {
            userInputEt.isEnabled = true
            userInputEt.hint = "Модель загружается, можно уже печатать..."
            userActionFab.isEnabled = false
        }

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
            showAttachMenu()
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
        val sb = StringBuilder(if (modelTitle.isEmpty()) "Модель загружается..." else "Модель: " + modelTitle)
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
        pm.menu.add(0, 9, 8, "Робот: учить действиям")
        pm.setOnMenuItemClickListener { item ->
            when (item.itemId) {
                1 -> if (canAct()) showPromptLibrary() else notReady()
                2 -> if (canAct()) getText.launch(arrayOf("text/*")) else notReady()
                3 -> pickImage.launch("image/*")
                4 -> saveLastCode()
                5 -> copyLastAnswer()
                6 -> if (canAct()) showModels() else notReady()
                7 -> exitApp()
                8 -> toggleThink()
                9 -> showRobotDialog()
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
                    engineDirty = false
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
        if (Robot.ENABLED) {
            val ms = Robot.macroNames(this)
            if (ms.isNotEmpty()) {
                if (sb.isNotEmpty()) sb.append("\n\n")
                sb.append("ДЕЙСТВИЯ РОБОТА (записаны пользователем). Чтобы выполнить, напиши [[macro: название]]. Можно несколько через точку с запятой, а также: открой <приложение>; закрой <приложение>; домой; назад; подожди N.\nНазвания: ")
                sb.append(ms.joinToString("; "))
            }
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

    // ---------- Уроки: обучение подсказками ----------

    private fun lastPair(): Pair<String, String>? {
        var i = messages.size - 1
        while (i >= 0) {
            val m = messages[i]
            if (!m.isUser) {
                val a = ThinkFormat.answerOnly(m.content)
                var j = i - 1
                while (j >= 0 && !messages[j].isUser) j--
                if (a.isNotBlank() && j >= 0) {
                    val q = messages[j].content
                    if (!q.startsWith("/") && !q.startsWith("=")) return Pair(q, a)
                }
            }
            i--
        }
        return null
    }

    private fun withLessons(question: String): String {
        val hits = lessons.relevant(question)
        if (hits.isEmpty()) return question
        Toast.makeText(this, "Использую уроков: " + hits.size, Toast.LENGTH_SHORT).show()
        val sb = StringBuilder("Подсказки из прошлого обучения (если подходят, используй их):\n")
        for (l in hits) {
            sb.append("Вопрос: ").append(l.q).append("\n")
            sb.append(if (l.good) "Хороший ответ: " else "Правильный ответ: ").append(l.a).append("\n\n")
        }
        sb.append("Новый вопрос пользователя: ").append(question)
        return sb.toString()
    }

    // ---------- Робот ----------

    override fun onResume() {
        super.onResume()
        askMacroName()
    }

    private fun showRobotDialog() {
        if (!Robot.ENABLED) {
            AlertDialog.Builder(this)
                .setTitle("Робот")
                .setMessage("В этой сборке робот выключен. Чтобы включить, создай в репозитории GitHub пустой файл macro.flag и дождись новой сборки.")
                .setPositiveButton("Понятно", null)
                .show()
            return
        }
        val items = arrayOf(
            "1. Включить службу доступа",
            "2. Разрешить поверх других окон",
            "3. Показать кнопку AI",
            "Скрыть кнопку AI",
            "Мои действия",
            "Как пользоваться"
        )
        AlertDialog.Builder(this)
            .setTitle("Робот")
            .setItems(items) { _, which ->
                when (which) {
                    0 -> Robot.openAccessibilitySettings(this)
                    1 -> Robot.openOverlaySettings(this)
                    2 -> Toast.makeText(this, Robot.setOverlay(this, true), Toast.LENGTH_LONG).show()
                    3 -> Toast.makeText(this, Robot.setOverlay(this, false), Toast.LENGTH_LONG).show()
                    4 -> showMacros()
                    5 -> showRobotHelp()
                }
            }
            .setNegativeButton("Закрыть", null)
            .show()
    }

    private fun showMacros() {
        val names = Robot.macroNames(this)
        if (names.isEmpty()) {
            Toast.makeText(this, "Записанных действий пока нет", Toast.LENGTH_SHORT).show()
            return
        }
        AlertDialog.Builder(this)
            .setTitle("Мои действия (нажми, чтобы удалить)")
            .setItems(names.toTypedArray()) { _, which ->
                val n = names[which]
                AlertDialog.Builder(this)
                    .setTitle("Удалить действие?")
                    .setMessage(n)
                    .setPositiveButton("Удалить") { _, _ ->
                        Robot.deleteMacro(this, n)
                        Toast.makeText(this, "Удалено", Toast.LENGTH_SHORT).show()
                    }
                    .setNegativeButton("Отмена", null)
                    .show()
            }
            .setNegativeButton("Закрыть", null)
            .show()
    }

    private fun showRobotHelp() {
        AlertDialog.Builder(this)
            .setTitle("Как научить ИИ действию")
            .setMessage(
                "1. Пункт 1: включи службу доступа Limeai (Android покажет предупреждение, это нормально).\n" +
                    "2. Пункт 2: разреши показ поверх других окон. На Xiaomi ещё зайди в Настройки, Приложения, Limeai, Другие разрешения и включи всплывающие окна в фоне и автозапуск.\n" +
                    "3. Пункт 3: появится кнопка AI, её можно двигать пальцем.\n" +
                    "4. Открой нужное приложение, нажми AI, затем Научить ИИ, сделай нужные нажатия, снова нажми AI и Стоп записи.\n" +
                    "5. Откроется Limeai: назови действие, например Открой Kinemaster.\n" +
                    "6. Запуск: /выполни Открой Kinemaster; закрой Kinemaster. Или модель сама напишет [[macro: название]] и спросит разрешение.\n\n" +
                    "Записываются только простые нажатия. Прокрутка, перетаскивание, ввод текста и игры не записываются."
            )
            .setPositiveButton("Понятно", null)
            .show()
    }

    private fun askMacroName() {
        if (!Robot.ENABLED || namingShown || !Robot.hasPending(this)) return
        namingShown = true
        val input = EditText(this)
        input.hint = "Например: Открой Kinemaster"
        AlertDialog.Builder(this)
            .setTitle("Как назвать это действие?")
            .setView(input)
            .setCancelable(false)
            .setPositiveButton("Сохранить") { _, _ ->
                namingShown = false
                val name = input.text.toString().trim()
                if (name.isEmpty() || !Robot.savePending(this, name)) {
                    Robot.discardPending(this)
                    Toast.makeText(this, "Название не введено, запись удалена", Toast.LENGTH_LONG).show()
                } else {
                    Toast.makeText(this, "Сохранено. Запуск: /выполни " + name, Toast.LENGTH_LONG).show()
                }
            }
            .setNegativeButton("Удалить запись") { _, _ ->
                namingShown = false
                Robot.discardPending(this)
            }
            .show()
    }

    // ---------- ИИ сам управляет телефоном ----------

    private fun agentNote(text: String) {
        messages.add(Message(UUID.randomUUID().toString(), text, false))
        messageAdapter.notifyDataSetChanged()
        messagesRv.scrollToPosition(messages.size - 1)
    }

    private fun endAgent(msg: String) {
        agentTask = null
        generating = false
        userActionFab.setImageResource(R.drawable.outline_send_24)
        userInputEt.isEnabled = true
        userActionFab.isEnabled = true
        localReply(msg)
    }

    private fun startAgent(task: String) {
        agentTask = task
        agentSteps = 0
        Robot.agentBegin(this)
        userInputEt.isEnabled = false
        userActionFab.isEnabled = false
        lifecycleScope.launch(Dispatchers.IO) {
            val screen = Robot.agentScreen(this@MainActivity)
            withContext(Dispatchers.Main) {
                generate(AGENT_RULES + "\n\nЗадача: " + task + "\n\nЭкран сейчас:\n" + screen + AGENT_REMINDER, 0)
            }
        }
    }

    private fun handleAgentStep(text: String) {
        val m = AGENT_REGEX.find(text)
        if (m == null) {
            endAgent("ИИ не выбрал действие, остановлено. Ответ модели:\n" + text.take(200))
            return
        }
        val kind = m.groupValues[1].lowercase()
        val arg = m.groupValues[2].trim()
        if (kind == "done") {
            endAgent("Готово: " + arg)
            return
        }
        if (agentSteps >= MAX_AGENT_STEPS) {
            endAgent("Достигнут лимит шагов (" + MAX_AGENT_STEPS + "). Остановлено.")
            return
        }
        agentSteps++
        lifecycleScope.launch(Dispatchers.IO) {
            val res = Robot.agentAct(this@MainActivity, kind, arg)
            withContext(Dispatchers.Main) {
                if (agentTask == null) return@withContext
                if (Robot.agentCancelled(this@MainActivity)) {
                    endAgent("Остановлено кнопкой AI.")
                    return@withContext
                }
                agentNote("Шаг " + agentSteps + ": " + kind + " " + arg + " -> " + res.first)
                generate(
                    "Результат: " + res.first + "\nЭкран сейчас:\n" + res.second + AGENT_REMINDER,
                    0
                )
            }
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
        } catch (e: Exception) {
            Log.w(TAG, "Exit cleanup failed", e)
        }
        finishAffinity()
        Process.killProcess(Process.myPid())
    }

    private fun showChat(chat: ChatStore.Chat) {
        currentChat = chat
        prepared = false
        messages.clear()
        for ((u, t) in chat.msgs) {
            messages.add(Message(UUID.randomUUID().toString(), t, u))
        }
        messageAdapter.notifyDataSetChanged()
        messagesRv.scrollToPosition(maxOf(messages.size - 1, 0))
        refreshStatus()
        prefs().edit().putString(PREF_LAST_CHAT, chat.id).apply()
    }

    /** Чат открывается сразу. Подготовка модели (сброс и системный промт) идёт при первой отправке. */
    private fun openChat(chat: ChatStore.Chat, reload: Boolean) {
        startKeepAlive()
        showChat(chat)
        busy = false
        userInputEt.hint = "Напиши сообщение"
        userInputEt.isEnabled = true
        userActionFab.isEnabled = true
    }

    private suspend fun ensurePrepared() {
        if (prepared) return
        val file = modelFile ?: return
        val chat = currentChat ?: return
        if (engineDirty) {
            engine.cleanUp()
            engine.loadModel(file.path)
            engineDirty = false
        }
        val sys = buildSystem(chat)
        if (sys.isNotBlank()) engine.setSystemPrompt(sys)
        prepared = true
    }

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
        try {
            val alreadyLoaded = engine.state.value is InferenceEngine.State.ModelReady
            if (!alreadyLoaded) {
                withContext(Dispatchers.IO) { engine.loadModel(file.path) }
            }
            withContext(Dispatchers.Main) {
                modelFile = file
                modelTitle = file.name
                isModelReady = true
                engineDirty = alreadyLoaded
                userActionFab.setImageResource(R.drawable.outline_send_24)
                userInputEt.hint = "Напиши сообщение"
                userInputEt.isEnabled = true
                userActionFab.isEnabled = true
                startKeepAlive()
                refreshStatus()
            }
        } catch (e: Exception) {
            Log.e(TAG, "Auto load failed", e)
            withContext(Dispatchers.Main) {
                userActionFab.isEnabled = true
                userInputEt.isEnabled = false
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
                    engineDirty = false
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
        if (low == "/хорошо") {
            val p = lastPair()
            if (p == null) {
                localReply("Нечего запоминать: сначала задай вопрос и получи ответ.")
            } else {
                lessons.add(p.first, p.second, true)
                localReply("Урок сохранён: этот ответ хороший. Всего уроков: " + lessons.count())
            }
            return
        }
        if (low.startsWith("/неверно")) {
            val fix = userMsg.substring("/неверно".length).trim()
            val p = lastPair()
            if (fix.isEmpty()) {
                localReply("Напиши правильный ответ после команды. Например: /неверно x = 5")
            } else if (p == null) {
                localReply("Нечего исправлять: сначала задай вопрос.")
            } else {
                lessons.add(p.first, fix, false)
                localReply("Урок сохранён: запомнен правильный ответ. Всего уроков: " + lessons.count())
            }
            return
        }
        if (low.startsWith("/урок") && !low.startsWith("/уроки")) {
            val body = userMsg.substring("/урок".length).trim()
            val eq = body.indexOf("=")
            if (eq <= 0 || eq == body.length - 1) {
                localReply("Формат: /урок вопрос = ответ")
            } else {
                lessons.add(body.substring(0, eq), body.substring(eq + 1), false)
                localReply("Урок сохранён. Всего уроков: " + lessons.count())
            }
            return
        }
        if (low == "/уроки") {
            val l = lessons.last(5)
            localReply(
                if (l.isEmpty()) "Уроков пока нет. Научи командой /неверно или /хорошо."
                else "Всего уроков: " + lessons.count() + "\nПоследние:\n" + l.joinToString("\n") { "- " + it.q.take(60) + " => " + it.a.take(60) }
            )
            return
        }
        if (low == "/забудь уроки") {
            lessons.clear()
            localReply("Все уроки стёрты.")
            return
        }
        if (low.startsWith("/сделай")) {
            val task = userMsg.substring("/сделай".length).trim()
            if (task.isEmpty()) {
                localReply("Напиши задачу. Например: /сделай открой настройки и найди пункт Wi-Fi")
            } else if (!Robot.ENABLED) {
                localReply("Робот не включён в этой сборке (нужен файл macro.flag).")
            } else if (!Robot.isServiceOn(this)) {
                localReply("Сначала включи службу доступа: скрепка, Робот, пункт 1.")
            } else {
                AlertDialog.Builder(this)
                    .setTitle("ИИ будет управлять телефоном")
                    .setMessage("ИИ сам будет смотреть экран и нажимать. Следи за ним. Остановить: красный квадрат в Limeai или кнопка AI, затем «Остановить действие». Платить, удалять и отправлять он не будет. Продолжить?")
                    .setPositiveButton("Да, начать") { _, _ -> startAgent(task) }
                    .setNegativeButton("Отмена", null)
                    .show()
            }
            return
        }
        if (low.startsWith("/выполни")) {
            val a = userMsg.substring("/выполни".length).trim()
            localReply(
                if (a.isEmpty()) "Напиши, что выполнить. Например: /выполни Открой Kinemaster; закрой Kinemaster"
                else Robot.run(this, a)
            )
            return
        }
        if (low == "/действия") {
            val n = Robot.macroNames(this)
            localReply(if (n.isEmpty()) "Записанных действий пока нет." else "Мои действия:\n" + n.joinToString("\n"))
            return
        }
        if (low == "/робот") {
            showRobotDialog()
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

        generate(withLessons(userMsg), 0)
    }

    private fun updateLastAssistant(text: String) {
        val n = messages.size
        if (n == 0 || messages[n - 1].isUser) return
        messages.removeAt(n - 1).copy(content = text).let { messages.add(it) }
        messageAdapter.notifyItemChanged(messages.size - 1)
        messagesRv.scrollToPosition(messages.size - 1)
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
            var lastUi = 0L
            var lastSave = System.currentTimeMillis()
            try {
                ensurePrepared()
                engineDirty = true
                engine.sendUserPrompt(prompt, 2048).collect { token ->
                    lastAssistantMsg.append(token)
                    val now = System.currentTimeMillis()
                    if (now - lastUi >= 120) {
                        lastUi = now
                        val snap = lastAssistantMsg.toString()
                        val doSave = now - lastSave >= 5000
                        if (doSave) lastSave = now
                        withContext(Dispatchers.Main) {
                            updateLastAssistant(snap)
                            if (doSave) saveCurrent()
                        }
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
        if (rawText.isNotEmpty()) updateLastAssistant(rawText)
        if (rawText.contains("<think>") && !rawText.contains("</think>")) {
            setLastMessage(rawText + "</think>")
        }
        val text = ThinkFormat.answerOnly(rawText)
        if (agentTask != null) {
            if (completed) handleAgentStep(text) else endAgent("Остановлено.")
            return
        }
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
                "macro" -> Robot.run(this, arg)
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
            "macro" -> "Выполнить действия робота: " + arg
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
        private const val MAX_AGENT_STEPS = 12
        private val AGENT_REGEX = Regex("\\[\\[(tap|type|scroll|open|back|home|wait|done)(?::\\s*([^\\]]*))?\\]\\]", RegexOption.IGNORE_CASE)
        private const val AGENT_REMINDER = "\nОтветь строкой пояснения и ОДНИМ действием: [[tap: N]], [[type: N | текст]], [[scroll: down]], [[open: имя]], [[back]], [[done: итог]]."
        private const val AGENT_RULES = "Ты управляешь телефоном по задаче пользователя. На каждом шаге ты видишь экран как список элементов с номерами и выбираешь ОДНО действие в двойных скобках:\n" +
            "[[tap: 5]] нажать элемент 5\n[[type: 3 | текст]] ввести текст в поле 3\n[[scroll: down]] или [[scroll: up]] прокрутить\n" +
            "[[open: приложение]] открыть приложение\n[[back]] назад, [[home]] домой, [[wait]] подождать\n[[done: итог]] когда задача выполнена.\n" +
            "Если нужное приложение не открыто, сначала [[open: имя]]. Не придумывай элементы, которых нет в списке. Оплату, удаление и отправку не выполняй."
        private val ACTION_REGEX = Regex("\\[\\[(open|url|search|alarm|timer|macro):([^\\]]*)\\]\\]", RegexOption.IGNORE_CASE)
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
            "/хорошо  запомнить последний ответ как хороший\n" +
            "/неверно правильный ответ  научить на ошибке\n" +
            "/урок вопрос = ответ, /уроки, /забудь уроки\n" +
            "/выполни Открой X; закрой X  действия робота\n" +
            "/сделай задача  ИИ сам смотрит экран и управляет телефоном\n" +
            "/действия, /робот\n" +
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
        "model-${java.lang.Long.toHexString(System.currentTimeMillis())}"
    }
}
'''

LESSONS = r'''package com.example.llama

import org.json.JSONArray
import org.json.JSONObject
import java.io.File

data class Lesson(val q: String, val a: String, val good: Boolean)

/** Память «уроков»: пары вопрос и правильный ответ. Веса модели не меняются, уроки подставляются в подсказку. */
class LessonStore(private val file: File) {

    private val items = ArrayList<Lesson>()

    init {
        load()
    }

    private fun load() {
        items.clear()
        try {
            if (!file.exists()) return
            val arr = JSONArray(file.readText(Charsets.UTF_8))
            for (i in 0 until arr.length()) {
                val o = arr.getJSONObject(i)
                items.add(Lesson(o.optString("q"), o.optString("a"), o.optBoolean("good", false)))
            }
        } catch (e: Exception) {
            items.clear()
        }
    }

    private fun save() {
        val arr = JSONArray()
        for (l in items) {
            val o = JSONObject()
            o.put("q", l.q)
            o.put("a", l.a)
            o.put("good", l.good)
            arr.put(o)
        }
        file.writeText(arr.toString(), Charsets.UTF_8)
    }

    fun add(q: String, a: String, good: Boolean) {
        items.add(Lesson(q.trim().take(400), a.trim().take(600), good))
        while (items.size > 300) items.removeAt(0)
        save()
    }

    fun count(): Int = items.size

    fun clear() {
        items.clear()
        save()
    }

    fun last(n: Int): List<Lesson> = items.takeLast(n)

    private fun words(s: String): Set<String> {
        val out = HashSet<String>()
        for (w in s.lowercase().split(Regex("[^\\p{L}\\p{N}]+"))) {
            if (w.length >= 4) out.add(w.take(5))
        }
        return out
    }

    fun relevant(question: String, max: Int = 3): List<Lesson> {
        val qw = words(question)
        if (qw.isEmpty()) return emptyList()
        val scored = ArrayList<Pair<Int, Lesson>>()
        for (l in items) {
            val lw = words(l.q)
            var score = 0
            for (w in qw) {
                if (w in lw) score++
            }
            if (score >= 2 || (score >= 1 && qw.size <= 3)) scored.add(Pair(score, l))
        }
        scored.sortByDescending { it.first }
        return scored.take(max).map { it.second }
    }
}
'''

RSCRIPT = r'''package com.example.llama

object RobotScript {
    /** Делит запись вида «Открой Kinemaster; закрой Kinemaster» на отдельные шаги. */
    fun split(text: String): List<String> {
        return text
            .replace("(", "")
            .replace(")", "")
            .split(';', ',', '\n')
            .map { it.trim() }
            .filter { it.isNotEmpty() }
    }
}
'''

MSTORE = r'''package com.example.llama

import org.json.JSONArray
import org.json.JSONObject
import java.io.File

data class MacroStep(
    val pkg: String,
    val id: String,
    val text: String,
    val desc: String,
    val x: Int,
    val y: Int,
    val gap: Long,
    val path: String = "",
    val dur: Long = 0L
)

data class Macro(val name: String, val pkg: String, val steps: List<MacroStep>)

/** Хранит записанные действия робота в личной папке приложения. */
class MacroStore(private val dir: File) {

    init {
        if (!dir.exists()) dir.mkdirs()
    }

    private fun safeName(n: String): String {
        val s = n.lowercase().trim().replace(Regex("[^\\p{L}\\p{N}]+"), "_").trim('_')
        return if (s.isEmpty()) "macro" else s.take(60)
    }

    private fun fileFor(name: String) = File(dir, safeName(name) + ".json")

    private fun pendingFile() = File(dir, "_pending.json")

    private fun toJson(name: String, pkg: String, steps: List<MacroStep>): JSONObject {
        val o = JSONObject()
        o.put("name", name)
        o.put("pkg", pkg)
        val arr = JSONArray()
        for (s in steps) {
            val j = JSONObject()
            j.put("pkg", s.pkg)
            j.put("id", s.id)
            j.put("text", s.text)
            j.put("desc", s.desc)
            j.put("x", s.x)
            j.put("y", s.y)
            j.put("gap", s.gap)
            j.put("path", s.path)
            j.put("dur", s.dur)
            arr.put(j)
        }
        o.put("steps", arr)
        return o
    }

    private fun fromFile(f: File): Macro? {
        return try {
            val o = JSONObject(f.readText(Charsets.UTF_8))
            val arr = o.optJSONArray("steps") ?: JSONArray()
            val steps = ArrayList<MacroStep>()
            for (i in 0 until arr.length()) {
                val j = arr.getJSONObject(i)
                steps.add(
                    MacroStep(
                        j.optString("pkg"), j.optString("id"), j.optString("text"), j.optString("desc"),
                        j.optInt("x"), j.optInt("y"), j.optLong("gap", 1000L),
                        j.optString("path"), j.optLong("dur", 0L)
                    )
                )
            }
            Macro(o.optString("name"), o.optString("pkg"), steps)
        } catch (e: Exception) {
            null
        }
    }

    fun savePending(pkg: String, steps: List<MacroStep>) {
        pendingFile().writeText(toJson("", pkg, steps).toString(), Charsets.UTF_8)
    }

    fun hasPending(): Boolean = pendingFile().exists()

    fun discardPending() {
        pendingFile().delete()
    }

    fun commitPending(name: String): Boolean {
        val clean = name.trim()
        if (clean.isEmpty()) return false
        val p = fromFile(pendingFile()) ?: return false
        fileFor(clean).writeText(toJson(clean, p.pkg, p.steps).toString(), Charsets.UTF_8)
        pendingFile().delete()
        return true
    }

    private fun all(): List<Macro> {
        val files = dir.listFiles() ?: return emptyList()
        val out = ArrayList<Macro>()
        for (f in files) {
            if (!f.name.endsWith(".json") || f.name == "_pending.json") continue
            val m = fromFile(f)
            if (m != null && m.name.isNotEmpty()) out.add(m)
        }
        out.sortBy { it.name.lowercase() }
        return out
    }

    fun names(): List<String> = all().map { it.name }

    fun findExact(query: String): Macro? {
        val q = query.trim().lowercase()
        return all().firstOrNull { it.name.lowercase() == q }
    }

    fun findFuzzy(query: String): Macro? {
        val q = query.trim().lowercase()
        if (q.isEmpty()) return null
        return all().firstOrNull { val n = it.name.lowercase(); n.contains(q) || q.contains(n) }
    }

    fun delete(name: String): Boolean {
        val m = findExact(name) ?: return false
        return fileFor(m.name).delete()
    }
}
'''

ROBOT_ON = r'''package com.example.llama

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.Settings
import java.io.File

object Robot {
    const val ENABLED = true

    private fun store(ctx: Context) = MacroStore(File(ctx.filesDir, "macros"))

    fun isServiceOn(ctx: Context): Boolean = LimeRobotService.instance != null

    fun openAccessibilitySettings(ctx: Context) {
        ctx.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }

    fun openOverlaySettings(ctx: Context) {
        ctx.startActivity(
            Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:" + ctx.packageName))
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        )
    }

    fun setOverlay(ctx: Context, on: Boolean): String {
        val s = LimeRobotService.instance
            ?: return "Служба доступа не включена. Сначала пункт «1. Включить службу доступа»."
        s.setOverlayVisible(on)
        return if (on) "Кнопка AI показана поверх экрана" else "Кнопка AI скрыта"
    }

    fun run(ctx: Context, script: String): String {
        val s = LimeRobotService.instance
            ?: return "Служба доступа не включена. Меню скрепки, пункт Робот, шаг 1."
        return s.runScript(script)
    }

    fun macroNames(ctx: Context): List<String> = store(ctx).names()

    fun deleteMacro(ctx: Context, name: String): Boolean = store(ctx).delete(name)

    fun hasPending(ctx: Context): Boolean = store(ctx).hasPending()

    fun savePending(ctx: Context, name: String): Boolean = store(ctx).commitPending(name)

    fun discardPending(ctx: Context) {
        store(ctx).discardPending()
    }

    fun findPackage(ctx: Context, query: String): Pair<String, String>? {
        val pm = ctx.packageManager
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

    fun agentBegin(ctx: Context) {
        LimeRobotService.instance?.agentBegin()
    }

    fun agentScreen(ctx: Context): String =
        LimeRobotService.instance?.screenText() ?: "(служба доступа не включена)"

    fun agentAct(ctx: Context, kind: String, arg: String): Pair<String, String> =
        LimeRobotService.instance?.agentAct(kind, arg) ?: Pair("служба доступа не включена", "")

    fun agentCancelled(ctx: Context): Boolean =
        LimeRobotService.instance?.isCancelRequested() ?: true
}
'''

ROBOT_OFF = r'''package com.example.llama

import android.content.Context

object Robot {
    const val ENABLED = false

    private const val OFF = "Робот не включён в этой сборке (нужен файл macro.flag в репозитории)."

    fun isServiceOn(ctx: Context): Boolean = false
    fun openAccessibilitySettings(ctx: Context) {}
    fun openOverlaySettings(ctx: Context) {}
    fun setOverlay(ctx: Context, on: Boolean): String = OFF
    fun run(ctx: Context, script: String): String = OFF
    fun macroNames(ctx: Context): List<String> = emptyList()
    fun deleteMacro(ctx: Context, name: String): Boolean = false
    fun hasPending(ctx: Context): Boolean = false
    fun savePending(ctx: Context, name: String): Boolean = false
    fun discardPending(ctx: Context) {}
    fun findPackage(ctx: Context, query: String): Pair<String, String>? = null
    fun agentBegin(ctx: Context) {}
    fun agentScreen(ctx: Context): String = ""
    fun agentAct(ctx: Context, kind: String, arg: String): Pair<String, String> = Pair(OFF, "")
    fun agentCancelled(ctx: Context): Boolean = true
}
'''

SERVICE_R = r'''package com.example.llama

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.app.ActivityManager
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.Path
import android.graphics.PixelFormat
import android.graphics.Rect
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import java.io.File
import java.util.concurrent.Callable
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import kotlin.math.abs

/**
 * Служба «Робот»: запоминает нажатия, пока включена запись, и повторяет их по команде.
 * Пока запись не включена, служба ничего не читает с экрана.
 */
class LimeRobotService : AccessibilityService() {

    companion object {
        @Volatile
        var instance: LimeRobotService? = null
    }

    private val main = Handler(Looper.getMainLooper())
    private val worker = Executors.newSingleThreadExecutor()
    private var wm: WindowManager? = null
    private var rootBox: LinearLayout? = null
    private var panel: LinearLayout? = null
    private var recBtn: Button? = null
    private var stopRunBtn: Button? = null
    private var bubble: TextView? = null
    private var overlayLp: WindowManager.LayoutParams? = null
    private var gestBtn: Button? = null
    private var captureView: View? = null
    private val agentNodes = ArrayList<AccessibilityNodeInfo>()

    @Volatile
    private var recording = false

    @Volatile
    private var running = false

    @Volatile
    private var cancelRun = false

    private var steps = ArrayList<MacroStep>()
    private var recStartPkg = ""
    private var lastEventTime = 0L

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
        wm = getSystemService(Context.WINDOW_SERVICE) as WindowManager
        if (getSharedPreferences("robot", Context.MODE_PRIVATE).getBoolean("overlay", false)) {
            showOverlay()
        }
    }

    override fun onUnbind(intent: Intent?): Boolean {
        instance = null
        removeOverlay()
        return super.onUnbind(intent)
    }

    override fun onInterrupt() {}

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        if (!recording || event == null) return
        if (event.eventType != AccessibilityEvent.TYPE_VIEW_CLICKED) return
        val pkg = event.packageName?.toString() ?: return
        if (pkg == packageName) return
        val src = event.source ?: return
        try {
            val r = Rect()
            src.getBoundsInScreen(r)
            val now = System.currentTimeMillis()
            val gap = if (lastEventTime == 0L) 1000L else (now - lastEventTime).coerceIn(600L, 3000L)
            lastEventTime = now
            val pass = src.isPassword
            val text = if (pass) "" else (src.text?.toString() ?: "").take(80)
            val desc = (src.contentDescription?.toString() ?: "").take(80)
            steps.add(MacroStep(pkg, src.viewIdResourceName ?: "", text, desc, r.centerX(), r.centerY(), gap))
        } finally {
            src.recycle()
        }
    }

    // ---------- Кнопка поверх экрана ----------

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    private fun toast(msg: String) {
        main.post { Toast.makeText(applicationContext, msg, Toast.LENGTH_LONG).show() }
    }

    fun setOverlayVisible(on: Boolean) {
        getSharedPreferences("robot", Context.MODE_PRIVATE).edit().putBoolean("overlay", on).apply()
        main.post { if (on) showOverlay() else removeOverlay() }
    }

    private fun showOverlay() {
        if (rootBox != null) return
        val manager = wm ?: return

        val box = LinearLayout(this)
        box.orientation = LinearLayout.VERTICAL

        val b = TextView(this)
        b.text = "AI"
        b.setTextColor(Color.WHITE)
        b.textSize = 16f
        b.gravity = Gravity.CENTER
        val circle = GradientDrawable()
        circle.shape = GradientDrawable.OVAL
        circle.setColor(Color.parseColor("#6FA314"))
        b.background = circle
        box.addView(b, LinearLayout.LayoutParams(dp(52), dp(52)))

        val p = LinearLayout(this)
        p.orientation = LinearLayout.VERTICAL
        p.setPadding(dp(8), dp(8), dp(8), dp(8))
        val bg = GradientDrawable()
        bg.cornerRadius = dp(14).toFloat()
        bg.setColor(Color.parseColor("#E61F1E1D"))
        p.background = bg
        p.visibility = View.GONE

        val rec = Button(this)
        rec.text = "Научить: кнопки"
        rec.setOnClickListener { toggleRecording(false) }
        p.addView(rec)

        val gest = Button(this)
        gest.text = "Научить: жесты и свайпы"
        gest.setOnClickListener { toggleRecording(true) }
        p.addView(gest)

        val stopRun = Button(this)
        stopRun.text = "Остановить действие"
        stopRun.setOnClickListener {
            cancelRun = true
            setPanelVisible(false)
        }
        p.addView(stopRun)

        val hide = Button(this)
        hide.text = "Скрыть кнопку"
        hide.setOnClickListener { setOverlayVisible(false) }
        p.addView(hide)

        box.addView(p, LinearLayout.LayoutParams(dp(230), LinearLayout.LayoutParams.WRAP_CONTENT))

        val lp = WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE,
            PixelFormat.TRANSLUCENT
        )
        lp.gravity = Gravity.TOP or Gravity.START
        lp.x = dp(8)
        lp.y = dp(220)

        var downX = 0f
        var downY = 0f
        var startX = 0
        var startY = 0
        var moved = false
        b.setOnTouchListener { _, e ->
            when (e.action) {
                MotionEvent.ACTION_DOWN -> {
                    downX = e.rawX
                    downY = e.rawY
                    startX = lp.x
                    startY = lp.y
                    moved = false
                    true
                }
                MotionEvent.ACTION_MOVE -> {
                    val dx = (e.rawX - downX).toInt()
                    val dy = (e.rawY - downY).toInt()
                    if (abs(dx) > dp(6) || abs(dy) > dp(6)) moved = true
                    if (moved) {
                        lp.x = startX + dx
                        lp.y = startY + dy
                        manager.updateViewLayout(box, lp)
                    }
                    true
                }
                MotionEvent.ACTION_UP -> {
                    if (!moved) {
                        setPanelVisible(panel?.visibility != View.VISIBLE)
                    }
                    true
                }
                else -> false
            }
        }

        rootBox = box
        overlayLp = lp
        panel = p
        recBtn = rec
        gestBtn = gest
        stopRunBtn = stopRun
        bubble = b
        manager.addView(box, lp)
        refreshButtons()
    }

    private fun setPanelVisible(visible: Boolean) {
        panel?.visibility = if (visible) View.VISIBLE else View.GONE
        val box = rootBox
        val lp = overlayLp
        if (box != null && lp != null) {
            try {
                wm?.updateViewLayout(box, lp)
            } catch (e: Exception) {
                // окно уже убрано
            }
        }
    }

    private fun removeOverlay() {
        val box = rootBox ?: return
        try {
            wm?.removeView(box)
        } catch (e: Exception) {
            // окно уже убрано
        }
        rootBox = null
        overlayLp = null
        panel = null
        recBtn = null
        gestBtn = null
        stopRunBtn = null
        bubble = null
        removeCapture()
    }

    private fun refreshButtons() {
        main.post {
            recBtn?.text = if (recording) "Стоп записи" else "Научить: кнопки"
            gestBtn?.visibility = if (recording) View.GONE else View.VISIBLE
            val d = bubble?.background as? GradientDrawable
            d?.setColor(Color.parseColor(if (recording) "#D32F2F" else "#6FA314"))
            bubble?.text = if (recording) "REC" else "AI"
        }
    }

    // ---------- Запись ----------

    private fun toggleRecording(gestures: Boolean) {
        if (recording) stopRecording() else startRecording(gestures)
    }

    private fun removeCapture() {
        val v = captureView ?: return
        try {
            wm?.removeView(v)
        } catch (e: Exception) {
            // окно уже убрано
        }
        captureView = null
    }

    private fun bringBubbleToFront() {
        val box = rootBox ?: return
        val lp = overlayLp ?: return
        try {
            wm?.removeView(box)
            wm?.addView(box, lp)
        } catch (e: Exception) {
            // не удалось поднять кнопку
        }
    }

    private fun encodePath(pts: List<IntArray>): String {
        val maxN = 30
        val use = ArrayList<IntArray>()
        if (pts.size <= maxN) {
            use.addAll(pts)
        } else {
            for (i in 0 until maxN) use.add(pts[i * (pts.size - 1) / (maxN - 1)])
        }
        return use.joinToString(";") { it[0].toString() + "," + it[1].toString() + "," + it[2].toString() }
    }

    private fun startGestureCapture() {
        val manager = wm ?: return
        val v = View(this)
        v.setBackgroundColor(Color.parseColor("#14FF0000"))
        val lp = WindowManager.LayoutParams(
            WindowManager.LayoutParams.MATCH_PARENT,
            WindowManager.LayoutParams.MATCH_PARENT,
            WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
            PixelFormat.TRANSLUCENT
        )
        val pts = ArrayList<IntArray>()
        var t0 = 0L
        v.setOnTouchListener { _, e ->
            when (e.action) {
                MotionEvent.ACTION_DOWN -> {
                    pts.clear()
                    t0 = e.eventTime
                    pts.add(intArrayOf(e.rawX.toInt(), e.rawY.toInt(), 0))
                    true
                }
                MotionEvent.ACTION_MOVE -> {
                    val last = pts.lastOrNull()
                    val x = e.rawX.toInt()
                    val y = e.rawY.toInt()
                    if (last == null || abs(x - last[0]) + abs(y - last[1]) >= 8) {
                        pts.add(intArrayOf(x, y, (e.eventTime - t0).toInt()))
                    }
                    true
                }
                MotionEvent.ACTION_UP -> {
                    pts.add(intArrayOf(e.rawX.toInt(), e.rawY.toInt(), (e.eventTime - t0).toInt()))
                    val now = System.currentTimeMillis()
                    val gap = if (lastEventTime == 0L) 1000L else (now - lastEventTime).coerceIn(500L, 4000L)
                    val dur = (pts.last()[2].toLong()).coerceIn(60L, 5000L)
                    steps.add(MacroStep(recStartPkg, "", "", "", pts[0][0], pts[0][1], gap, encodePath(pts), dur))
                    // пропускаем жест в приложение: на время убираем перехват касаний
                    val path = pathFrom(encodePath(pts))
                    lp.flags = lp.flags or WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
                    try {
                        manager.updateViewLayout(v, lp)
                    } catch (ex: Exception) {
                        // окно уже убрано
                    }
                    worker.execute {
                        dispatchPath(path, dur)
                        lastEventTime = System.currentTimeMillis()
                        main.post {
                            lp.flags = lp.flags and WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE.inv()
                            try {
                                manager.updateViewLayout(v, lp)
                            } catch (ex: Exception) {
                                // окно уже убрано
                            }
                        }
                    }
                    true
                }
                else -> false
            }
        }
        manager.addView(v, lp)
        captureView = v
        bringBubbleToFront()
    }

    private fun pathFrom(encoded: String): Path {
        val path = Path()
        var first = true
        for (part in encoded.split(";")) {
            val c = part.split(",")
            if (c.size < 2) continue
            val x = c[0].toFloatOrNull() ?: continue
            val y = c[1].toFloatOrNull() ?: continue
            if (first) {
                path.moveTo(x, y)
                first = false
            } else {
                path.lineTo(x, y)
            }
        }
        if (first) path.moveTo(1f, 1f)
        return path
    }

    private fun startRecording(gestures: Boolean) {
        if (running) {
            toast("Сейчас выполняется действие")
            return
        }
        steps = ArrayList()
        lastEventTime = 0L
        val cur = rootInActiveWindow?.packageName?.toString() ?: ""
        recStartPkg = if (cur == packageName) "" else cur
        recording = true
        refreshButtons()
        setPanelVisible(false)
        if (gestures) {
            startGestureCapture()
            toast("Запись жестов. Касания сработают, когда уберёшь палец. Потом нажми AI и «Стоп записи».")
        } else {
            toast("Запись идёт. Нажимай нужные кнопки, потом нажми AI и «Стоп записи».")
        }
    }

    private fun stopRecording() {
        recording = false
        removeCapture()
        refreshButtons()
        setPanelVisible(false)
        if (steps.isEmpty()) {
            toast("Ничего не записано. Нажми кнопки на экране между стартом и стопом.")
            return
        }
        MacroStore(File(filesDir, "macros")).savePending(recStartPkg, steps)
        try {
            startActivity(
                Intent(this, MainActivity::class.java)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            )
        } catch (e: Exception) {
            toast("Запись сохранена. Открой Limeai, чтобы дать ей название.")
        }
    }

    // ---------- Выполнение ----------

    fun runScript(script: String): String {
        val parts = RobotScript.split(script)
        if (parts.isEmpty()) return "Нечего выполнять"
        if (running) return "Уже выполняется другое действие"
        if (recording) return "Сначала закончи запись"
        running = true
        cancelRun = false
        main.post { setPanelVisible(false) }
        worker.execute {
            var msg = "Готово"
            try {
                for (p in parts) {
                    if (cancelRun) {
                        msg = "Остановлено"
                        break
                    }
                    if (!runPart(p)) {
                        msg = "Не знаю действия: " + p
                        break
                    }
                }
            } catch (e: Exception) {
                msg = "Ошибка: " + e.message
            }
            running = false
            toast(msg)
        }
        return "Запускаю: " + parts.joinToString(" → ")
    }

    private fun runPart(p: String): Boolean {
        val store = MacroStore(File(filesDir, "macros"))
        val low = p.lowercase()
        val exact = store.findExact(p)
        if (exact != null) {
            playMacro(exact)
            return true
        }
        when {
            low.startsWith("открой ") -> {
                openApp(p.substring(7).trim())
                Thread.sleep(2500)
                return true
            }
            low.startsWith("закрой ") -> {
                closeApp(p.substring(7).trim())
                return true
            }
            low == "домой" -> {
                performGlobalAction(GLOBAL_ACTION_HOME)
                Thread.sleep(800)
                return true
            }
            low == "назад" -> {
                performGlobalAction(GLOBAL_ACTION_BACK)
                Thread.sleep(800)
                return true
            }
            low == "недавние" -> {
                performGlobalAction(GLOBAL_ACTION_RECENTS)
                Thread.sleep(800)
                return true
            }
            low.startsWith("подожди") -> {
                val n = Regex("\\d+").find(low)?.value?.toIntOrNull() ?: 1
                Thread.sleep(n.coerceIn(1, 60) * 1000L)
                return true
            }
        }
        val fuzzy = store.findFuzzy(p)
        if (fuzzy != null) {
            playMacro(fuzzy)
            return true
        }
        return false
    }

    private fun launchPackage(pkg: String): Boolean {
        val i = packageManager.getLaunchIntentForPackage(pkg) ?: return false
        i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        main.post {
            try {
                startActivity(i)
            } catch (e: Exception) {
                toast("Не смог открыть приложение")
            }
        }
        return true
    }

    private fun openApp(name: String) {
        val app = Robot.findPackage(this, name)
        if (app == null) {
            toast("Не нашёл приложение: " + name)
            return
        }
        launchPackage(app.second)
    }

    private fun closeApp(name: String) {
        val app = Robot.findPackage(this, name) ?: return
        performGlobalAction(GLOBAL_ACTION_HOME)
        Thread.sleep(700)
        try {
            (getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager).killBackgroundProcesses(app.second)
        } catch (e: Exception) {
            // не удалось закрыть
        }
    }

    private fun playMacro(m: Macro) {
        if (m.pkg.isNotEmpty() && launchPackage(m.pkg)) {
            Thread.sleep(2500)
        }
        for (s in m.steps) {
            if (cancelRun) return
            Thread.sleep(s.gap)
            clickStep(s)
        }
    }

    private fun clickStep(s: MacroStep) {
        if (s.path.isNotEmpty()) {
            dispatchPath(pathFrom(s.path), s.dur.coerceIn(60L, 5000L))
            return
        }
        var done = false
        val rootNode = rootInActiveWindow
        if (rootNode != null) {
            var nodes: List<AccessibilityNodeInfo> = emptyList()
            if (s.id.isNotEmpty()) nodes = rootNode.findAccessibilityNodeInfosByViewId(s.id) ?: emptyList()
            if (nodes.isEmpty() && s.text.isNotEmpty()) nodes = rootNode.findAccessibilityNodeInfosByText(s.text) ?: emptyList()
            if (nodes.isEmpty() && s.desc.isNotEmpty()) nodes = rootNode.findAccessibilityNodeInfosByText(s.desc) ?: emptyList()
            var best: AccessibilityNodeInfo? = null
            var bestD = Int.MAX_VALUE
            val r = Rect()
            for (n in nodes) {
                n.getBoundsInScreen(r)
                val d = abs(r.centerX() - s.x) + abs(r.centerY() - s.y)
                if (d < bestD) {
                    bestD = d
                    best = n
                }
            }
            var cur: AccessibilityNodeInfo? = best
            while (cur != null && !cur.isClickable) cur = cur.parent
            if (cur != null && cur.performAction(AccessibilityNodeInfo.ACTION_CLICK)) done = true
        }
        if (!done) tapAt(s.x, s.y)
    }

    private fun tapAt(x: Int, y: Int) {
        val path = Path()
        path.moveTo(x.toFloat(), y.toFloat())
        dispatchPath(path, 60)
    }

    private fun swipe(x1: Float, y1: Float, x2: Float, y2: Float) {
        val path = Path()
        path.moveTo(x1, y1)
        path.lineTo(x2, y2)
        dispatchPath(path, 350)
    }

    private fun dispatchPath(path: Path, dur: Long) {
        val gesture = GestureDescription.Builder()
            .addStroke(GestureDescription.StrokeDescription(path, 0, dur))
            .build()
        val latch = CountDownLatch(1)
        dispatchGesture(gesture, object : AccessibilityService.GestureResultCallback() {
            override fun onCompleted(gestureDescription: GestureDescription?) {
                latch.countDown()
            }

            override fun onCancelled(gestureDescription: GestureDescription?) {
                latch.countDown()
            }
        }, null)
        latch.await(2, TimeUnit.SECONDS)
    }

    // ---------- Режим «ИИ сам управляет телефоном» ----------

    private val dangerWords = listOf(
        "оплат", "купить", "покупк", "заказать", "удалить", "удалени", "отправить",
        "перевести", "перевод", "pay", "buy", "delete", "send", "purchase", "order"
    )

    fun agentBegin() {
        cancelRun = false
    }

    fun isCancelRequested(): Boolean = cancelRun

    private fun nodeLabel(n: AccessibilityNodeInfo): String {
        if (n.isPassword) return "пароль"
        val t = n.text?.toString()
        if (!t.isNullOrBlank()) return t.take(40)
        val d = n.contentDescription?.toString()
        if (!d.isNullOrBlank()) return d.take(40)
        val id = n.viewIdResourceName
        if (!id.isNullOrBlank()) return id.substringAfter('/').take(40)
        return ""
    }

    private fun walk(n: AccessibilityNodeInfo?, depth: Int) {
        if (n == null || depth > 30 || agentNodes.size >= 30) return
        if (!n.isVisibleToUser) return
        val label = nodeLabel(n)
        if (label.isNotEmpty() || n.isEditable) agentNodes.add(n)
        for (i in 0 until n.childCount) walk(n.getChild(i), depth + 1)
    }

    fun screenText(): String {
        val rootNode = rootInActiveWindow ?: return "(экран недоступен)"
        agentNodes.clear()
        walk(rootNode, 0)
        val sb = StringBuilder()
        sb.append("Приложение: ").append(rootNode.packageName ?: "?").append("\n")
        for ((i, n) in agentNodes.withIndex()) {
            val type = when {
                n.isPassword -> "поле пароля"
                n.isEditable -> "поле"
                n.isClickable -> "кнопка"
                n.isScrollable -> "список"
                else -> "текст"
            }
            sb.append(i + 1).append(". [").append(type).append("] ").append(nodeLabel(n)).append("\n")
        }
        if (agentNodes.isEmpty()) sb.append("(нет элементов)\n")
        return sb.toString().take(1800)
    }

    fun agentAct(kind: String, arg: String): Pair<String, String> {
        val result = try {
            worker.submit(Callable<String> { doAgentAct(kind, arg) }).get(25, TimeUnit.SECONDS)
        } catch (e: Exception) {
            "ошибка: " + (e.message ?: "неизвестная")
        }
        try {
            Thread.sleep(1200)
        } catch (e: InterruptedException) {
            // пропускаем
        }
        return Pair(result, screenText())
    }

    private fun doAgentAct(kind: String, arg: String): String {
        when (kind) {
            "tap" -> {
                val n = arg.trim().toIntOrNull() ?: return "нужен номер элемента"
                return agentTap(n)
            }
            "type" -> {
                val bar = arg.indexOf('|')
                if (bar <= 0) return "формат: [[type: номер | текст]]"
                val n = arg.substring(0, bar).trim().toIntOrNull() ?: return "нужен номер поля"
                return agentType(n, arg.substring(bar + 1).trim())
            }
            "scroll" -> {
                val dm = resources.displayMetrics
                val w = dm.widthPixels.toFloat()
                val h = dm.heightPixels.toFloat()
                if (arg.trim().lowercase().startsWith("up")) {
                    swipe(w / 2, h * 0.30f, w / 2, h * 0.72f)
                } else {
                    swipe(w / 2, h * 0.72f, w / 2, h * 0.30f)
                }
                return "прокручено"
            }
            "open" -> {
                val app = Robot.findPackage(this, arg.trim()) ?: return "приложение не найдено: " + arg
                launchPackage(app.second)
                Thread.sleep(2500)
                return "открыто: " + app.first
            }
            "back" -> {
                performGlobalAction(GLOBAL_ACTION_BACK)
                return "назад"
            }
            "home" -> {
                performGlobalAction(GLOBAL_ACTION_HOME)
                return "домой"
            }
            "wait" -> {
                Thread.sleep(2000)
                return "ожидание"
            }
        }
        return "неизвестное действие"
    }

    private fun agentTap(n: Int): String {
        if (n < 1 || n > agentNodes.size) return "нет элемента с таким номером"
        val node = agentNodes[n - 1]
        val label = nodeLabel(node)
        val low = label.lowercase()
        for (d in dangerWords) {
            if (low.contains(d)) return "ЗАПРЕЩЕНО: «" + label + "» требует подтверждения. Пусть пользователь нажмёт сам."
        }
        node.refresh()
        var cur: AccessibilityNodeInfo? = node
        while (cur != null && !cur.isClickable) cur = cur.parent
        if (cur != null && cur.performAction(AccessibilityNodeInfo.ACTION_CLICK)) return "нажато: " + label
        val r = Rect()
        node.getBoundsInScreen(r)
        tapAt(r.centerX(), r.centerY())
        return "нажато по координатам: " + label
    }

    private fun agentType(n: Int, text: String): String {
        if (n < 1 || n > agentNodes.size) return "нет поля с таким номером"
        val node = agentNodes[n - 1]
        if (node.isPassword) return "ЗАПРЕЩЕНО: поле пароля, вводит только пользователь"
        if (!node.isEditable) return "это не поле ввода"
        val args = Bundle()
        args.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text.take(200))
        return if (node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)) "введено" else "не удалось ввести"
    }
}
'''

A11Y = r'''<?xml version="1.0" encoding="utf-8"?>
<accessibility-service xmlns:android="http://schemas.android.com/apk/res/android"
    android:accessibilityEventTypes="typeViewClicked|typeWindowStateChanged"
    android:accessibilityFeedbackType="feedbackGeneric"
    android:accessibilityFlags="flagDefault|flagReportViewIds|flagIncludeNotImportantViews"
    android:canPerformGestures="true"
    android:canRetrieveWindowContent="true"
    android:description="@string/a11y_desc"
    android:notificationTimeout="100" />
'''

STRINGS3 = r'''<resources>
    <string name="app_name">Limeai</string>
    <string name="a11y_desc">Робот Limeai повторяет нажатия, которые ты сам записал для него, и открывает приложения по твоей команде. Во время записи он запоминает только названия нажатых кнопок. Записанное хранится только на этом телефоне.</string>
</resources>
'''

SERVICE2 = r'''package com.example.llama

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.graphics.drawable.Icon
import android.os.IBinder
import android.os.Process

class ModelService : Service() {

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == "EXIT") {
            stopForeground(true)
            stopSelf()
            Process.killProcess(Process.myPid())
            return START_NOT_STICKY
        }
        val channelId = "limeai_model"
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.createNotificationChannel(
            NotificationChannel(channelId, "Limeai работает", NotificationManager.IMPORTANCE_LOW)
        )
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val exitPi = PendingIntent.getService(
            this, 1, Intent(this, ModelService::class.java).setAction("EXIT"),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val exitAction = Notification.Action.Builder(
            Icon.createWithResource(this, R.drawable.ic_notify), "Выйти и освободить память", exitPi
        ).build()
        val n = Notification.Builder(this, channelId)
            .setContentTitle("Limeai")
            .setContentText("Модель в памяти, приложение готово")
            .setSmallIcon(R.drawable.ic_notify)
            .setContentIntent(open)
            .addAction(exitAction)
            .setOngoing(true)
            .build()
        startForeground(1, n)
        return START_NOT_STICKY
    }
}
'''

macro_on = pathlib.Path("macro.flag").exists()

w(kt / "MainActivity.kt", MAIN7)
w(kt / "LessonStore.kt", LESSONS)
w(kt / "RobotScript.kt", RSCRIPT)
w(kt / "MacroStore.kt", MSTORE)
w(kt / "ModelService.kt", SERVICE2)
w(kt / "Robot.kt", ROBOT_ON if macro_on else ROBOT_OFF)
w(res / "values/strings.xml", STRINGS3)

if macro_on:
    w(kt / "LimeRobotService.kt", SERVICE_R)
    (res / "xml").mkdir(parents=True, exist_ok=True)
    w(res / "xml/accessibility_config.xml", A11Y)
    _m3 = mf.read_text(encoding="utf-8")
    if "LimeRobotService" not in _m3:
        _anchor = '    <uses-permission android:name="android.permission.INTERNET" />\n'
        assert _anchor in _m3
        _m3 = _m3.replace(
            _anchor,
            _anchor
            + '    <uses-permission android:name="android.permission.SYSTEM_ALERT_WINDOW" />\n'
            + '    <uses-permission android:name="android.permission.KILL_BACKGROUND_PROCESSES" />\n',
        )
        _svc = (
            '        <service\n'
            '            android:name=".LimeRobotService"\n'
            '            android:exported="true"\n'
            '            android:label="Limeai Робот"\n'
            '            android:permission="android.permission.BIND_ACCESSIBILITY_SERVICE">\n'
            '            <intent-filter>\n'
            '                <action android:name="android.accessibilityservice.AccessibilityService" />\n'
            '            </intent-filter>\n'
            '            <meta-data\n'
            '                android:name="android.accessibilityservice"\n'
            '                android:resource="@xml/accessibility_config" />\n'
            '        </service>\n'
        )
        assert _m3.count("    </application>") == 1
        _m3 = _m3.replace("    </application>", _svc + "    </application>")
        mf.write_text(_m3, encoding="utf-8")
    print("Robot ENABLED (macro.flag)")
else:
    print("Robot disabled (no macro.flag)")
print("Patch 3 applied: lessons + robot + gestures + agent + fast start")
