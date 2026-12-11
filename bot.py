import asyncio, html, logging, os, re, shutil, tempfile, time
from datetime import datetime
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, FSInputFile, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiohttp import web
import db, video

TOKEN=os.environ['BOT_TOKEN']; ADMINS={int(x) for x in os.getenv('ADMIN_IDS','').replace(' ','').split(',') if x}
SELLER=os.getenv('SELLER','@vxsgde'); LOCAL_API=os.getenv('LOCAL_API_URL')
DL_LIMIT=2000*1024*1024 if LOCAL_API else 20*1024*1024
PRICE_WEEK=int(os.getenv('PRICE_WEEK','150')); PRICE_FOREVER=int(os.getenv('PRICE_FOREVER','1000'))
jobs=asyncio.Semaphore(max(1,int(os.getenv('MAX_JOBS','1')))); paid_cooldown={}
class Make(StatesGroup): banner=State(); main_video=State(); times=State(); voice=State(); duration=State()
class Grant(StatesGroup): user=State(); days=State(); stars=State()
user_r,admin_r=Router(),Router(); admin_r.message.filter(F.from_user.id.in_(ADMINS)); admin_r.callback_query.filter(F.from_user.id.in_(ADMINS))
def esc(x): return html.escape(str(x or ''))
def fmt_date(ts): return datetime.fromtimestamp(ts).strftime('%d.%m.%Y %H:%M')
def status_text(u):
    if u['forever']: return '💎 Подписка: навсегда'
    if u['sub_until']>time.time(): return f"💎 Подписка до {fmt_date(u['sub_until'])}"
    return '🆓 Бесплатный раз: '+('использован' if u['free_used'] else 'доступен')
def main_kb(uid):
    b=InlineKeyboardBuilder(); b.button(text='🎬 Сделать баннер',callback_data='make'); b.button(text='💎 Подписка',callback_data='sub'); b.button(text='👤 Профиль',callback_data='me')
    if uid in ADMINS: b.button(text='🛠 Админка',callback_data='adm')
    b.adjust(1); return b.as_markup()
def back_kb():
    b=InlineKeyboardBuilder(); b.button(text='⬅️ В меню',callback_data='menu'); return b.as_markup()
def parse_times(s):
    out=[]
    for p in re.split(r'[;,\s]+',s.strip()):
        if not p: continue
        parts=p.split(':')
        if len(parts)>3 or not all(re.fullmatch(r'\d+(\.\d+)?',x) for x in parts): raise ValueError(p)
        n=0
        for x in parts: n=n*60+float(x)
        out.append(n)
    if not out: raise ValueError('empty')
    return out

def duration_kb():
    b=InlineKeyboardBuilder(); b.button(text='⚡ Автоматически',callback_data='dur:auto'); b.button(text='✍️ Вручную',callback_data='dur:manual'); b.button(text='⬅️ В меню',callback_data='menu'); b.adjust(1); return b.as_markup()

@user_r.message(CommandStart())
async def start(m:Message,state:FSMContext):
    await state.clear(); await db.upsert_user(m.from_user.id,m.from_user.username)
    await m.answer('Привет! Я вставляю рекламный баннер в видео: удаляю зелёный фон, останавливаю основной ролик на стоп-кадре и показываю баннер с озвучкой.\n\nПервое видео — бесплатно.',reply_markup=main_kb(m.from_user.id))
@user_r.callback_query(F.data=='menu')
async def menu(c:CallbackQuery,state:FSMContext):
    await state.clear(); await c.message.edit_text('Главное меню:',reply_markup=main_kb(c.from_user.id)); await c.answer()
@user_r.callback_query(F.data=='me')
async def me(c:CallbackQuery):
    await db.upsert_user(c.from_user.id,c.from_user.username); u=await db.get_user(c.from_user.id)
    await c.message.edit_text(f"{status_text(u)}\n🎞 Видео сделано: {u['videos']}",reply_markup=back_kb()); await c.answer()
def sub_text(): return f'💎 <b>Подписка</b>\n\n• Неделя — {PRICE_WEEK} ⭐\n• Навсегда — {PRICE_FOREVER} ⭐\n\nОплата: отправь звёзды {SELLER} и нажми кнопку ниже. Подписка активируется после проверки.'
@user_r.callback_query(F.data=='sub')
async def sub(c:CallbackQuery):
    b=InlineKeyboardBuilder(); b.button(text=f'Я оплатил — неделя ({PRICE_WEEK}⭐)',callback_data=f'paid:7:{PRICE_WEEK}'); b.button(text=f'Я оплатил — навсегда ({PRICE_FOREVER}⭐)',callback_data=f'paid:0:{PRICE_FOREVER}'); b.button(text='⬅️ В меню',callback_data='menu'); b.adjust(1)
    await c.message.edit_text(sub_text(),reply_markup=b.as_markup()); await c.answer()
@user_r.callback_query(F.data.startswith('paid:'))
async def paid(c:CallbackQuery,bot:Bot):
    if time.time()-paid_cooldown.get(c.from_user.id,0)<60: return await c.answer('Заявка уже отправлена, подожди минуту',show_alert=True)
    paid_cooldown[c.from_user.id]=time.time(); _,days,stars=c.data.split(':'); uname='@'+c.from_user.username if c.from_user.username else 'без username'
    kb=InlineKeyboardBuilder(); kb.button(text='✅ Выдать',callback_data=f'g:{c.from_user.id}:{days}:{stars}'); kb.button(text='❌ Отклонить',callback_data=f'gx:{c.from_user.id}'); kb.adjust(2)
    for a in ADMINS:
        try: await bot.send_message(a,f"💸 Заявка на оплату\nПользователь: {esc(c.from_user.full_name)} ({uname}), id <code>{c.from_user.id}</code>\nТариф: {'навсегда' if days=='0' else days+' дн.'}, {stars} ⭐",reply_markup=kb.as_markup())
        except Exception: pass
    await c.answer('Заявка отправлена, ожидай подтверждения',show_alert=True)

@user_r.callback_query(F.data=='make')
async def make(c:CallbackQuery,state:FSMContext):
    await db.upsert_user(c.from_user.id,c.from_user.username)
    if not await db.has_access(c.from_user.id):
        b=InlineKeyboardBuilder(); b.button(text='💎 Купить подписку',callback_data='sub'); b.button(text='⬅️ В меню',callback_data='menu'); b.adjust(1)
        return await c.message.edit_text('Бесплатный раз использован. Нужна подписка.',reply_markup=b.as_markup())
    await state.set_state(Make.banner); await c.message.edit_text('Шаг 1/5. Отправь баннер: картинку, GIF или видео с зелёным фоном. Лучше файлом.',reply_markup=back_kb()); await c.answer()
@user_r.message(Make.banner,F.photo|F.video|F.animation|F.document)
async def got_banner(m:Message,state:FSMContext):
    if m.photo: fid,size,is_img=m.photo[-1].file_id,m.photo[-1].file_size or 0,True
    elif m.video: fid,size,is_img=m.video.file_id,m.video.file_size or 0,False
    elif m.animation: fid,size,is_img=m.animation.file_id,m.animation.file_size or 0,False
    else:
        mime=m.document.mime_type or ''
        if not mime.startswith(('image/','video/')): return await m.answer('Нужна картинка, GIF или видео.')
        fid,size,is_img=m.document.file_id,m.document.file_size or 0,mime.startswith('image/')
    if size>DL_LIMIT: return await m.answer('Баннер превышает лимит скачивания Telegram.')
    await state.update_data(banner=fid,banner_img=is_img); await state.set_state(Make.main_video); await m.answer('Шаг 2/5. Отправь основное видео, в которое вставить баннер.')
@user_r.message(Make.main_video,F.video|F.document)
async def got_main(m:Message,state:FSMContext):
    f=m.video or m.document
    if m.document and not (m.document.mime_type or '').startswith('video/'): return await m.answer('Нужно видеофайл.')
    if (f.file_size or 0)>DL_LIMIT: return await m.answer('Видео превышает лимит скачивания Telegram. Для больших файлов нужен локальный Bot API.')
    await state.update_data(main=f.file_id); await state.set_state(Make.times)
    await m.answer('Шаг 3/5. Укажи моменты вставки баннера. Например: <code>00:30;01:15</code>. Можно указать несколько тайм-кодов.')
@user_r.message(Make.times,F.text)
async def got_times(m:Message,state:FSMContext):
    try: times=parse_times(m.text)
    except ValueError: return await m.answer('Не понял тайм-коды. Пример: <code>00:30;01:15</code>')
    await state.update_data(times=times); await state.set_state(Make.voice)
    b=InlineKeyboardBuilder(); b.button(text='🎙 Добавить отдельную озвучку',callback_data='voice:add'); b.button(text='Пропустить',callback_data='voice:skip'); b.adjust(1)
    await m.answer('Шаг 4/5. Хочешь добавить отдельный аудиофайл с голосом? Если пропустить, будет использован звук самого видео-баннера (если он есть).',reply_markup=b.as_markup())
@user_r.callback_query(F.data.startswith('voice:'))
async def voice_choice(c:CallbackQuery,state:FSMContext):
    if c.data=='voice:add':
        await state.set_state(Make.voice); await state.update_data(await_voice=True); await c.message.edit_text('Отправь аудиофайл или голосовое сообщение с озвучкой.',reply_markup=back_kb())
    else:
        await state.update_data(voice=None); await state.set_state(Make.duration); await c.message.edit_text('Шаг 5/5. Выбери длительность показа баннера:',reply_markup=duration_kb())
    await c.answer()
@user_r.message(Make.voice,F.audio|F.voice|F.document)
async def got_voice(m:Message,state:FSMContext):
    f=m.audio or m.voice or m.document
    if m.document and not (m.document.mime_type or '').startswith('audio/'): return await m.answer('Отправь аудиофайл или голосовое сообщение.')
    if (f.file_size or 0)>DL_LIMIT: return await m.answer('Аудиофайл слишком большой.')
    await state.update_data(voice=f.file_id); await state.set_state(Make.duration); await m.answer('Озвучка добавлена. Выбери длительность:',reply_markup=duration_kb())
@user_r.callback_query(F.data.startswith('dur:'))
async def duration_choice(c:CallbackQuery,state:FSMContext,bot:Bot):
    if c.data=='dur:manual':
        await state.set_state(Make.duration); await state.update_data(need_duration=True); await c.message.edit_text('Введи длительность показа в секундах (от 1 до 120). Например: 8')
    else:
        await state.update_data(duration='auto'); await c.message.edit_text('⚡ Длительность будет определена автоматически по озвучке или видео-баннеру. Запускаю обработку...')
        await c.answer()
        await process_job(c.message,c.from_user.id,state,bot,auto=True)
        return
    await c.answer()
@user_r.message(Make.duration,F.text)
async def got_duration(m:Message,state:FSMContext,bot:Bot):
    try: d=float(m.text.replace(',','.'))
    except ValueError: return await m.answer('Введи число секунд, например 8.')
    if not 1<=d<=120: return await m.answer('Допустимо от 1 до 120 секунд.')
    await state.update_data(duration=d); await process_job(m,m.from_user.id,state,bot,auto=False)

async def process_job(message,user_id,state,bot,auto):
    if not await db.has_access(user_id): await state.clear(); return await message.answer('Нет доступа. Нужна подписка.',reply_markup=main_kb(user_id))
    data=await state.get_data(); await state.clear(); wait=await message.answer('⏳ Обрабатываю видео. Не закрывай чат — пришлю результат сюда.')
    tmp=tempfile.mkdtemp(prefix='banner_')
    try:
        async with jobs:
            mp,bp,op=f'{tmp}/main.mp4',f'{tmp}/banner',f'{tmp}/result.mp4'; vp=f'{tmp}/voice'
            logging.info('Video job started user=%s; downloads will be streamed to disk', user_id)
            await bot.download(data['main'],destination=mp); await bot.download(data['banner'],destination=bp)
            if data.get('voice'): await bot.download(data['voice'],destination=vp)
            duration=await asyncio.to_thread(video.auto_duration,bp,data['banner_img'],vp if data.get('voice') else None) if auto else float(data['duration'])
            logging.info('Video downloaded user=%s main_mb=%.1f banner_mb=%.1f duration=%.1fs', user_id, os.path.getsize(mp)/1048576, os.path.getsize(bp)/1048576, duration)
            await video.make_video(mp,bp,data['banner_img'],data['times'],duration,op,vp if data.get('voice') else None)
            logging.info('Video encoding completed user=%s output_mb=%.1f', user_id, os.path.getsize(op)/1048576)
        max_out=2000 if LOCAL_API else 50
        if os.path.getsize(op)>max_out*1024*1024: raise RuntimeError('Готовый файл превышает лимит отправки Telegram.')
        await message.answer_video(FSInputFile(op),caption=f'Готово ✅\nДлительность рекламной вставки: {duration:.1f} сек.',supports_streaming=True)
        await db.mark_used(user_id); await message.answer('Что дальше?',reply_markup=main_kb(user_id))
    except ValueError as e: await message.answer(f'⚠️ {esc(e)}')
    except Exception as e:
        logging.exception('video job failed'); await message.answer('Не удалось обработать видео. Проверь файлы и попробуй ещё раз. Использование не списано.')
        for a in ADMINS:
            try: await bot.send_message(a,f'Ошибка у {user_id}:\n<code>{esc(str(e)[-700:])}</code>')
            except Exception: pass
    finally:
        shutil.rmtree(tmp,ignore_errors=True)
        try: await wait.delete()
        except Exception: pass

# Admin panel

def adm_kb():
    b=InlineKeyboardBuilder(); b.button(text='📊 Статистика',callback_data='a_stats'); b.button(text='🎁 Выдать подписку',callback_data='a_grant'); b.button(text='👥 Подписчики',callback_data='a_subs'); b.button(text='⬅️ В меню',callback_data='menu'); b.adjust(1); return b.as_markup()
@admin_r.message(Command('admin'))
async def adm_cmd(m:Message,state:FSMContext): await state.clear(); await m.answer('🛠 Админ-панель',reply_markup=adm_kb())
@admin_r.callback_query(F.data=='adm')
async def adm_cb(c:CallbackQuery,state:FSMContext): await state.clear(); await c.message.edit_text('🛠 Админ-панель',reply_markup=adm_kb()); await c.answer()
@admin_r.callback_query(F.data=='a_stats')
async def a_stats(c:CallbackQuery):
    s=await db.stats(); await c.message.edit_text(f"📊 <b>Статистика</b>\n\nПользователей: {s['users']} (за 24ч: +{s['new_24h']})\nИспользовали бесплатный раз: {s['free_used']}\nАктивных подписок: {s['active']} + навсегда: {s['forever']}\nВидео сделано: {s['videos']}\n\nВыдач подписок: {s['grants']}\nДоход: {s['stars_total']} ⭐ (7 дн: {s['stars_7d']}, 30 дн: {s['stars_30d']})",reply_markup=adm_kb()); await c.answer()
@admin_r.callback_query(F.data=='a_subs')
async def a_subs(c:CallbackQuery):
    rows=await db.subscribers(); lines=[f"<code>{u['user_id']}</code> {esc('@'+u['username'] if u['username'] else '—')} — {'навсегда' if u['forever'] else 'до '+fmt_date(u['sub_until'])}" for u in rows]
    await c.message.edit_text('👥 <b>Подписчики</b>\n\n'+('\n'.join(lines) or 'Пока нет'),reply_markup=adm_kb()); await c.answer()
@admin_r.callback_query(F.data=='a_grant')
async def a_grant(c:CallbackQuery,state:FSMContext): await state.set_state(Grant.user); await c.message.edit_text('Кому выдать? Отправь id или @username.',reply_markup=back_kb()); await c.answer()
@admin_r.message(Grant.user,F.text)
async def g_user(m:Message,state:FSMContext):
    u=await db.find_user(m.text)
    if not u: return await m.answer('Не нашёл пользователя. Он должен запустить бота через /start.')
    await state.update_data(uid=u['user_id']); await state.set_state(Grant.days); await m.answer('На сколько дней? Число или «навсегда».')
@admin_r.message(Grant.days,F.text)
async def g_days(m:Message,state:FSMContext):
    t=m.text.strip().lower()
    if t=='навсегда': d=0
    elif t.isdigit() and int(t)>0: d=int(t)
    else: return await m.answer('Укажи число дней или «навсегда».')
    await state.update_data(days=d); await state.set_state(Grant.stars); await m.answer('Сколько звёзд заплатил пользователь? Число, 0 если бесплатно.')
@admin_r.message(Grant.stars,F.text)
async def g_stars(m:Message,state:FSMContext,bot:Bot):
    if not m.text.strip().isdigit(): return await m.answer('Нужно число.')
    d=await state.get_data(); await state.clear(); await do_grant(bot,m.from_user.id,d['uid'],d['days'],int(m.text)); await m.answer('✅ Подписка выдана',reply_markup=adm_kb())
async def do_grant(bot,admin_id,uid,days,stars):
    await db.grant(uid,days,stars,admin_id); u=await db.get_user(uid)
    try: await bot.send_message(uid,'🎉 Подписка активирована!\n'+status_text(u))
    except Exception: pass
@admin_r.callback_query(F.data.startswith('g:'))
async def quick_grant(c:CallbackQuery,bot:Bot):
    _,uid,days,stars=c.data.split(':'); uid=int(uid)
    if not await db.get_user(uid): return await c.answer('Пользователь не найден',show_alert=True)
    await do_grant(bot,c.from_user.id,uid,int(days),int(stars)); await c.message.edit_text(c.message.html_text+'\n\n✅ Выдано'); await c.answer()
@admin_r.callback_query(F.data.startswith('gx:'))
async def quick_reject(c:CallbackQuery,bot:Bot):
    uid=int(c.data.split(':')[1])
    try: await bot.send_message(uid,f'Оплата не найдена. Если ты оплатил — напиши {SELLER}.')
    except Exception: pass
    await c.message.edit_text(c.message.html_text+'\n\n❌ Отклонено'); await c.answer()

async def main():
    logging.basicConfig(level=logging.INFO); await db.init()
    session=AiohttpSession(api=TelegramAPIServer.from_base(LOCAL_API)) if LOCAL_API else None
    bot=Bot(TOKEN,session=session,default=DefaultBotProperties(parse_mode='HTML'))
    dp=Dispatcher(storage=MemoryStorage()); dp.include_routers(admin_r,user_r)
    # Render Web Service health endpoint; Telegram updates are still received by polling.
    app=web.Application(); app.router.add_get('/health', lambda request: web.json_response({'status':'ok'}))
    runner=web.AppRunner(app); await runner.setup()
    site=web.TCPSite(runner,'0.0.0.0',int(os.getenv('PORT','10000'))); await site.start()
    try: await dp.start_polling(bot)
    finally:
        await runner.cleanup(); await db.close(); await bot.session.close()
if __name__=='__main__': asyncio.run(main())
