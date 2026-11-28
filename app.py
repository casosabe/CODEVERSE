
import os, random, re, sqlite3, time, json, shlex
from datetime import datetime
from threading import Lock
from flask import Flask, render_template_string, request
from flask_socketio import SocketIO, emit

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "codeverse-dev-only-change-me")
socketio = SocketIO(app, cors_allowed_origins="*")
DB = os.environ.get("DATABASE_PATH", "mundo_comandos.db")
lock = Lock()
online = {}
rob_cd = {}
pending_fights = {}


TIERS = [("Básico",5000),("Plata",10000),("Oro",15000),("Diamante",20000),("Obsidiana",25000),("Bedrock",30000)]
PETS = ["Fénix","Unicornio","Panda","Oso","Dragón","Lobo","Zorro"]
ANIMALS = ["conejo","ciervo","jabalí","pato","pez","cabra","venado"]
MINERALS = {"carbón":10,"hierro":25,"cobre":35,"plata":60,"oro":100,"rubí":150,"diamante":250,"esmeralda":300}
JOBS = [("limpiar una tienda",50),("repartir pedidos",80),("cocinar en un restaurante",120),("construir una casa",180),("administrar una empresa",300)]
WORKERS = [("Aprendiz",50),("Empleado",100),("Especialista",160),("Experto",220)]
CRIMES = [("grafiti ilegal",100),("robo de una bicicleta",161),("asalto a una tienda",222),("robo de mercancía",283),("fraude comercial",344),("asalto a un almacén",405),("robo organizado",466),("atraco a una joyería",527),("gran golpe",588)]

def db():
    c=sqlite3.connect(DB,check_same_thread=False); c.row_factory=sqlite3.Row; return c
def init():
    with lock:
        c=db()
        c.execute("""CREATE TABLE IF NOT EXISTS players(
        username TEXT PRIMARY KEY COLLATE NOCASE, wallet INTEGER NOT NULL DEFAULT 500,
        bank INTEGER NOT NULL DEFAULT 0, tier INTEGER NOT NULL DEFAULT 0, pet TEXT,
        animals TEXT NOT NULL DEFAULT '', minerals TEXT NOT NULL DEFAULT '',
        worker TEXT, income INTEGER NOT NULL DEFAULT 0, inventory TEXT NOT NULL DEFAULT '', business TEXT, house TEXT, vehicle TEXT, xp INTEGER NOT NULL DEFAULT 0, level INTEGER NOT NULL DEFAULT 1, wanted INTEGER NOT NULL DEFAULT 0, protection INTEGER NOT NULL DEFAULT 0, daily TEXT NOT NULL DEFAULT '')""")
        c.commit()
        cols={r[1] for r in c.execute("PRAGMA table_info(players)")}
        extra={"inventory":"TEXT NOT NULL DEFAULT ''","business":"TEXT","house":"TEXT","vehicle":"TEXT","xp":"INTEGER NOT NULL DEFAULT 0","level":"INTEGER NOT NULL DEFAULT 1","wanted":"INTEGER NOT NULL DEFAULT 0","protection":"INTEGER NOT NULL DEFAULT 0","daily":"TEXT NOT NULL DEFAULT ''","pets":"TEXT NOT NULL DEFAULT '[]'","cooldowns":"TEXT NOT NULL DEFAULT '{}'"}
        for col,decl in extra.items():
            if col not in cols: c.execute(f"ALTER TABLE players ADD COLUMN {col} {decl}")
        # Migra la mascota antigua al nuevo inventario de mascotas sin perder datos.
        rows=c.execute("SELECT username,pet,pets FROM players").fetchall()
        for row in rows:
            if row[1] and (not row[2] or row[2] == "[]"):
                legacy={"species":row[1].replace(" ★", ""),"name":row[1].replace(" ★", ""),"power":10,"level":1}
                c.execute("UPDATE players SET pets=? WHERE username=?",(json.dumps([legacy],ensure_ascii=False),row[0]))
        c.commit(); c.close()
def player(name):
    c=db(); p=c.execute("SELECT * FROM players WHERE username=?",(name,)).fetchone(); c.close(); return p
def update(name,**kw):
    if not kw:return
    q=", ".join(k+"=?" for k in kw)
    with lock:
        c=db(); c.execute(f"UPDATE players SET {q} WHERE username=?",(*kw.values(),name)); c.commit(); c.close()
def add_item(old,item): return ",".join([x for x in (old or "").split(",") if x]+[item])
def inv_read(raw):
    result={}
    for part in (raw or "").split("|"):
        if ":" in part:
            key,val=part.rsplit(":",1)
            try: result[key]=int(val)
            except ValueError: pass
    return result
def inv_write(items): return "|".join(f"{k}:{v}" for k,v in items.items() if v>0)
def money(n): return f"{n:,}".replace(",",".")

def pets_read(raw):
    try:
        data=json.loads(raw or "[]")
        return data if isinstance(data,list) else []
    except (TypeError,ValueError):
        return []

def pets_write(items): return json.dumps(items,ensure_ascii=False)

def cooldowns_read(raw):
    try:
        data=json.loads(raw or "{}")
        return data if isinstance(data,dict) else {}
    except (TypeError,ValueError):
        return {}

def cooldown_left(p,key,seconds):
    last=int(cooldowns_read(p["cooldowns"]).get(key,0) or 0)
    return max(0,seconds-(int(time.time())-last))

def apply_cooldown(name,p,key):
    data=cooldowns_read(p["cooldowns"]); data[key]=int(time.time())
    update(name,cooldowns=json.dumps(data))

def cooldown_message(left):
    h,left=divmod(left,3600); m,sec=divmod(left,60)
    if h:return f"⏳ Debes esperar {h} h {m} min para volver a realizar esta actividad."
    if m:return f"⏳ Debes esperar {m} min {sec} s para volver a realizar esta actividad."
    return f"⏳ Debes esperar {sec} segundos para volver a realizar esta actividad."

def find_pet(pets,query):
    q=query.strip().strip('"').lower()
    return next((x for x in pets if x.get("species","").lower()==q or x.get("name","").lower()==q),None)

def pet_label(pet):
    species=pet.get("species","Mascota")
    nickname=pet.get("name",species)
    return f"{nickname} ({species})" if nickname.lower()!=species.lower() else species

def profile(p):
    tier,cap=TIERS[p["tier"]]
    return {"username":p["username"],"wallet":p["wallet"],"bank":p["bank"],"tier":tier,"cap":cap,
            "pet":p["pet"] or "Sin mascota","worker":p["worker"] or "Sin trabajador",
            "income":p["income"],"animals":[x for x in p["animals"].split(",") if x],
            "minerals":[x for x in p["minerals"].split(",") if x]}

def broadcast(text,who="SISTEMA",kind="system"):
    socketio.emit("message",{"who":who,"text":text,"kind":kind,"time":datetime.now().strftime("%H:%M:%S")})
def reply(text, name, raw):
    now=datetime.now().strftime("%H:%M")
    socketio.emit("message", {"who":name,"text":raw,"kind":"command_input","time":now})
    socketio.emit("message", {"who":"CODEVERSE","actor":name,"text":text,"kind":"command_result","time":now})

def command(name,raw):
    p=player(name); a=raw.split(); cmd=a[0].lower()
    if cmd==".d": cmd=".depositar"
    elif cmd==".r": cmd=".retirar"
    if cmd==".menu":
        return ("📖 MENÚ DE COMANDOS CODEVERSE\n\n"
                "💰 ECONOMÍA Y DINERO\n"
                ".trabajar — realiza un trabajo y gana efectivo.\n"
                ".depositar CANTIDAD — pasa efectivo a Yape.\n"
                ".depositar all / .d all — deposita todo tu efectivo disponible.\n"
                ".retirar CANTIDAD — pasa saldo de Yape a efectivo.\n"
                ".retirar all / .r all — retira todo tu saldo de Yape.\n"
                ".yape @jugador CANTIDAD — transfiere saldo a otro jugador.\n"
                ".cf CANTIDAD cara|cruz / .coinflip CANTIDAD cara|cruz — lanza una moneda. Si aciertas, recibes x1.9; si fallas, pierdes lo apostado.\n"
                ".diario — reclama tu recompensa diaria.\n"
                ".mejora — mejora tu membresía y el límite de Yape.\n"
                ".perfil — consulta tu perfil y tus saldos.\n\n"
                "⛏️ RECOLECCIÓN E INVENTARIO\n"
                ".pescar — pesca un pez y gana efectivo.\n"
                ".cazar — consigue un animal.\n"
                ".minar — extrae minerales y gana efectivo.\n"
                ".inventario — revisa tus objetos, minerales y animales.\n"
                ".vender OBJETO [CANTIDAD] — vende objetos de tu inventario.\n"
                ".tienda — muestra los artículos disponibles.\n"
                ".comprar OBJETO — compra un artículo de la tienda.\n\n"
                "🏪 TRABAJO Y NEGOCIOS\n"
                ".trabajos — consulta los trabajos disponibles.\n"
                ".contratar — contrata un trabajador.\n"
                ".cobrartrabajador — cobra lo producido por tu trabajador.\n"
                ".negocio comprar — compra un negocio.\n"
                ".negocio cobrar — cobra las ganancias del negocio.\n\n"
                "🐾 MASCOTAS\n"
                ".adoptar MASCOTA — adopta una mascota.\n"
                ".mascotas — consulta todas tus mascotas.\n"
                '.nombra "mascota" "nombre" — cambia el nombre de una mascota.\n'
                ".alimentar — alimenta a tu mascota principal.\n"
                ".jugar — juega con tu mascota.\n"
                ".entrenar — entrena a tu mascota principal y aumenta su fuerza.\n"
                ".explorar — envía a tu mascota a explorar.\n"
                ".evolucionar — intenta evolucionar tu mascota.\n\n"
                "⚔️ DELITOS Y COMPETENCIA\n"
                ".crimen — comete un delito y gana una recompensa.\n"
                ".robar @jugador — intenta robarle entre 100 y 500 monedas.\n"
                ".extorsionar @jugador CANTIDAD — exige efectivo a otro jugador; riesgo policial del 35%.\n"
                ".pelear @jugador — reta a otro jugador; acepta con .pelear \"mascota\".\n"
                ".policia — consulta tu nivel de búsqueda policial.\n"
                ".fugarse — intenta reducir tu búsqueda policial.\n"
                ".proteger — activa protección contra robos.\n\n"
                "🏠 VIDA Y VEHÍCULOS\n"
                ".casa — consulta tu casa; .casa comprar — compra una casa.\n"
                ".vehiculos — consulta tu vehículo.\n"
                ".comprarcoche — compra un coche.\n"
                ".viajar CIUDAD — viaja a una ciudad.\n"
                ".matrimonio — consulta la función de matrimonio (aún pendiente).\n"
                ".familia — consulta tu familia virtual.\n\n"
                "🏆 PROGRESO Y COMUNIDAD\n"
                ".top / .ranking — muestra el ranking de jugadores.\n"
                ".nivel — consulta tu nivel y experiencia.\n"
                ".logros — consulta tus logros.\n"
                ".misiones — muestra las misiones disponibles.\n"
                ".recompensa — indica cómo reclamar tu recompensa.\n"
                ".jugadores — muestra los jugadores registrados.\n\n"
                "Escribe .menu cuando quieras volver a ver esta lista.\n\n⏳ Cooldowns: pescar/cazar 4 min; minar/trabajar 5 min; contratar 2 h; cobrar trabajador/negocio 5 h; comprar negocio 6 h; pelear 4 min.")
    if cmd==".perfil": return f"Perfil de {name}: efectivo {money(p['wallet'])}, Yape {money(p['bank'])}, membresía {TIERS[p['tier']][0]}."
    if cmd==".jugadores":
        c=db(); rows=c.execute("SELECT username FROM players ORDER BY username").fetchall(); c.close()
        return "Jugadores registrados: "+", ".join(x["username"] for x in rows)
    if cmd==".trabajar":
        left=cooldown_left(p,"trabajar",300)
        if left:return cooldown_message(left)
        job,val=random.choice(JOBS); update(name,wallet=p["wallet"]+val); apply_cooldown(name,p,"trabajar"); return f"🧰 Trabajaste como {job} y ganaste {money(val)} monedas."
    if cmd==".cazar":
        left=cooldown_left(p,"cazar",240)
        if left:return cooldown_message(left)
        animal=random.choice(ANIMALS); update(name,animals=add_item(p["animals"],animal)); apply_cooldown(name,p,"cazar"); return f"🏹 Cacería exitosa: obtuviste {animal}. Se guardó en tu inventario."
    if cmd==".adoptar":
        if len(a)<2:return "Uso: .adoptar MASCOTA. Disponibles: "+", ".join(PETS)
        species=next((x for x in PETS if x.lower()==" ".join(a[1:]).lower()),None)
        if not species:return "Mascota no válida. Opciones: "+", ".join(PETS)
        owned=pets_read(p["pets"])
        if any(x.get("species"," ").lower()==species.lower() for x in owned):
            return f"Ya adoptaste un {species}. Puedes cambiarle el nombre con .nombra \"{species}\" \"nombre\"."
        pet={"species":species,"name":species,"power":random.randint(10,20),"level":1}
        owned.append(pet); update(name,pets=pets_write(owned),pet=species)
        broadcast(f"🐾 ¡{name} adoptó a {species}!",name)
        return f"🐾 ¡Adoptaste a {species}! Fuerza inicial: {pet['power']}. Usa .mascotas para ver tu equipo."
    if cmd==".nombra":
        try: parts=shlex.split(raw)
        except ValueError:return 'Uso: .nombra "mascota" "nombre"'
        if len(parts)!=3 or not parts[2].strip():return 'Uso: .nombra "mascota" "nombre"'
        owned=pets_read(p["pets"]); query=parts[1].lower(); new_name=parts[2].strip()[:24]
        pet=next((x for x in owned if x.get("species","").lower()==query or x.get("name","").lower()==query),None)
        if not pet:return "No tienes una mascota con ese nombre o especie. Revisa .mascotas."
        old=pet.get("name",pet.get("species","Mascota")); pet["name"]=new_name
        update(name,pets=pets_write(owned))
        return f"🏷️ {old} ahora se llama {new_name}."
    if cmd==".contratar":
        left=cooldown_left(p,"contratar",7200)
        if left:return cooldown_message(left)
        if p["worker"]:return "Ya tienes un trabajador contratado."
        worker,cost=random.choice(WORKERS)
        if p["wallet"]<cost:return f"Necesitas {money(cost)} monedas para contratar."
        update(name,wallet=p["wallet"]-cost,worker=worker,income=100 if worker=="Empleado" else cost); apply_cooldown(name,p,"contratar")
        return f"👷 Contrataste a {worker}. Usa .cobrartrabajador para cobrar su producción."
    if cmd==".cobrartrabajador":
        if not p["worker"]:return "No tienes trabajador. Usa .contratar."
        left=cooldown_left(p,"cobrartrabajador",18000)
        if left:return cooldown_message(left)
        update(name,wallet=p["wallet"]+p["income"]); apply_cooldown(name,p,"cobrartrabajador"); return f"Tu trabajador produjo {money(p['income'])} monedas."
    if cmd==".minar":
        left=cooldown_left(p,"minar",300)
        if left:return cooldown_message(left)
        m=random.choice(list(MINERALS)); val=MINERALS[m]
        update(name,wallet=p["wallet"]+val,minerals=add_item(p["minerals"],m)); apply_cooldown(name,p,"minar")
        return f"⛏️ Encontraste {m}. Ganaste {money(val)} monedas y se añadió al inventario."
    if cmd==".crimen":
        n=random.randint(1,9); crime,val=CRIMES[n-1]; update(name,wallet=p["wallet"]+val,wanted=min(5,p["wanted"]+1))
        return f"🚨 Crimen nivel {n}: {crime}. Recompensa: {money(val)} monedas."
    if cmd==".robar":
        if len(a)<2:return "Uso: .robar @jugador"
        target=a[1].lstrip("@"); victim=player(target)
        if not victim:return "Jugador no encontrado."
        if target.lower()==name.lower():return "No puedes robarte a ti mismo."
        remain=60-int(time.time()-rob_cd.get(name,0))
        if remain>0:return f"Espera {remain} segundos para volver a robar o extorsionar."
        if victim["protection"]>time.time():return "🛡️ Ese jugador tiene protección activa."
        if victim["wallet"]<100:return "Ese jugador no tiene suficientes monedas en efectivo."
        val=min(random.randint(100,500),victim["wallet"])
        rob_cd[name]=time.time()
        if random.random()<0.35:
            fine=val+100
            update(name,wallet=p["wallet"]-fine,wanted=min(5,p["wanted"]+1))
            broadcast(f"🚔 ¡La policía atrapó a {name} intentando robar a {target}! No se perdió dinero de la víctima y {name} recibió una multa de {money(fine)} monedas.")
            return f"🚨 ¡Te atraparon! Querías robar {money(val)} monedas. La multa fue de {money(fine)} monedas (robo intentado + 100)."
        update(target,wallet=victim["wallet"]-val)
        update(name,wallet=p["wallet"]+val)
        broadcast(f"🦹 {name} robó {money(val)} monedas a {target}.")
        return f"El robo tuvo éxito. Conseguistе {money(val)} monedas."
    if cmd==".extorsionar":
        if len(a)!=3 or not a[2].isdigit() or int(a[2])<=0:
            return "Uso: .extorsionar @jugador CANTIDAD"
        target=a[1].lstrip("@"); victim=player(target); val=int(a[2])
        if not victim:return "Jugador no encontrado."
        if target.lower()==name.lower():return "No puedes extorsionarte a ti mismo."
        remain=60-int(time.time()-rob_cd.get(name,0))
        if remain>0:return f"Espera {remain} segundos para volver a robar o extorsionar."
        if victim["protection"]>time.time():return "🛡️ Ese jugador tiene protección activa."
        if val>victim["wallet"]:return "La víctima no tiene suficiente efectivo para esa extorsión."
        rob_cd[name]=time.time()
        if random.random()<0.35:
            fine=val+100
            update(name,wallet=p["wallet"]-fine,wanted=min(5,p["wanted"]+1))
            broadcast(f"🚔 ¡La policía descubrió a {name} intentando extorsionar a {target}! La víctima conservó su dinero y {name} recibió una multa de {money(fine)} monedas.")
            return f"🚨 ¡Te atraparon! Intentaste extorsionar {money(val)} monedas. La multa fue de {money(fine)} monedas (cantidad exigida + 100)."
        update(target,wallet=victim["wallet"]-val)
        update(name,wallet=p["wallet"]+val)
        broadcast(f"💰 {name} extorsionó a {target} y obtuvo {money(val)} monedas.")
        return f"Extorsión exitosa. Recibiste {money(val)} monedas de {target}."
    if cmd in (".depositar",".retirar"):
        if len(a)<2:return f"Uso: {cmd} CANTIDAD o {cmd} all"
        all_mode=a[1].lower()=="all"
        if not all_mode and (not a[1].isdigit() or int(a[1])<=0):return f"Uso: {cmd} CANTIDAD o {cmd} all"
        cap=TIERS[p["tier"]][1]
        if cmd==".depositar":
            available=p["wallet"]
            room=max(0,cap-p["bank"])
            val=min(available,room) if all_mode else int(a[1])
            if val<=0:return "No tienes efectivo disponible o tu Yape llegó al límite."
            if available<val:return "No tienes suficiente efectivo."
            if p["bank"]+val>cap:return f"Superarías el límite de Yape ({money(cap)}). Usa .mejora cuando llegues al tope."
            new_cash=p["wallet"]-val; new_yape=p["bank"]+val
            update(name,wallet=new_cash,bank=new_yape)
            return f"🏦 Depositados {money(val)}. Efectivo: {money(new_cash)} · Yape: {money(new_yape)}."
        val=p["bank"] if all_mode else int(a[1])
        if val<=0:return "No tienes saldo disponible en Yape."
        if p["bank"]<val:return "No tienes suficiente saldo en Yape."
        new_cash=p["wallet"]+val; new_yape=p["bank"]-val
        update(name,wallet=new_cash,bank=new_yape)
        return f"🏦 Retiraste {money(val)}. Efectivo: {money(new_cash)} · Yape: {money(new_yape)}."
    if cmd==".yape":
        if len(a)<3 or not a[2].isdigit():return "Uso: .yape @jugador CANTIDAD"
        target=a[1].lstrip("@"); val=int(a[2]); other=player(target)
        if not other:return "Jugador no encontrado."
        if val<=0:return "La cantidad debe ser mayor que cero."
        if target.lower()==name.lower():return "No puedes transferirte a ti mismo."
        cap=TIERS[other["tier"]][1]
        if p["bank"]<val:return "No tienes suficiente saldo en Yape."
        if other["bank"]+val>cap:return "La cuenta Yape del destinatario superaría su límite."
        update(name,bank=p["bank"]-val); update(target,bank=other["bank"]+val)
        broadcast(f"💸 {name} transfirió {money(val)} monedas por Yape a {target}.","BANCO")
        return f"Transferencia completada: {money(val)} monedas enviadas a {target}."
    if cmd==".mejora":
        if p["tier"]>=5:return "🏆 Ya tienes la membresía máxima: Bedrock."
        tier,cap=TIERS[p["tier"]]
        if p["bank"]<cap:return f"Necesitas llenar tu Yape hasta {money(cap)} monedas para mejorar."
        total=p["wallet"]+p["bank"]; cost=total//2
        from_wallet=min(p["wallet"],cost); from_bank=cost-from_wallet
        update(name,wallet=p["wallet"]-from_wallet,bank=p["bank"]-from_bank,tier=p["tier"]+1)
        nxt,newcap=TIERS[p["tier"]+1]
        return f"💎 ¡Mejora completada! Ahora eres {nxt}. Costo: {money(cost)} monedas. Nuevo límite Yape: {money(newcap)}."
    if cmd==".pescar":
        left=cooldown_left(p,"pescar",240)
        if left:return cooldown_message(left)
        item,val=random.choice([("sardina",20),("trucha",45),("salmón",80),("pez dorado",150),("pez legendario",300)])
        d=inv_read(p["inventory"]); d[item]=d.get(item,0)+1
        update(name,inventory=inv_write(d),wallet=p["wallet"]+val); apply_cooldown(name,p,"pescar")
        return f"🎣 Pescaste {item}. Ganaste {val} monedas y se guardó en tu inventario."
    if cmd==".inventario":
        d=inv_read(p["inventory"])
        return "🎒 Inventario: "+(", ".join(f"{k} x{v}" for k,v in d.items()) or "vacío")+" | Minerales: "+(p["minerals"] or "ninguno")+" | Animales: "+(p["animals"] or "ninguno")
    if cmd==".vender":
        if len(a)<2: return "Uso: .vender OBJETO [CANTIDAD]. Primero consulta .inventario y elige el objeto exacto."
        qty=int(a[-1]) if len(a)>2 and a[-1].isdigit() else 1
        item=" ".join(a[1:-1] if len(a)>2 and a[-1].isdigit() else a[1:]).lower()
        d=inv_read(p["inventory"]); key=next((k for k in d if k.lower()==item),None)
        prices={"sardina":20,"trucha":45,"salmón":80,"pez dorado":150,"pez legendario":300,"comida":15,"poción":25,"piedra":5,"madera":8}
        if not key:
            minerals=[x for x in (p["minerals"] or "").split(",") if x]
            animals=[x for x in (p["animals"] or "").split(",") if x]
            if item in [x.lower() for x in minerals]:
                actual=next(x for x in minerals if x.lower()==item); price=MINERALS.get(actual,10)
                if qty!=1:return "Los minerales se venden de uno en uno por ahora."
                minerals.remove(actual); update(name,minerals=",".join(minerals),wallet=p["wallet"]+price)
                return f"💰 Vendiste 1 {actual} por {price} monedas."
            if item in [x.lower() for x in animals]:
                actual=next(x for x in animals if x.lower()==item)
                if qty!=1:return "Los animales se venden de uno en uno por ahora."
                animals.remove(actual); update(name,animals=",".join(animals),wallet=p["wallet"]+35)
                return f"💰 Vendiste 1 {actual} por 35 monedas."
            return "Ese objeto no está en tu inventario. Usa .inventario y escribe .vender NOMBRE_DEL_OBJETO [CANTIDAD]."
        if qty<1 or d[key]<qty: return f"Cantidad inválida. Tienes {d[key]} de {key}."
        total=prices.get(key.lower(),20)*qty; d[key]-=qty
        update(name,inventory=inv_write(d),wallet=p["wallet"]+total)
        return f"💰 Vendiste {qty} x {key} por {money(total)} monedas."
    if cmd==".tienda": return "🛒 Tienda: comida 30, poción 50, piedra 5, madera 8. Usa .comprar OBJETO."
    if cmd==".comprar":
        item=" ".join(a[1:]).lower(); prices={"comida":30,"poción":50,"piedra":5,"madera":8}
        if item not in prices: return "Objeto no disponible. Consulta .tienda."
        if p["wallet"]<prices[item]: return "No tienes suficientes monedas."
        d=inv_read(p["inventory"]); d[item]=d.get(item,0)+1
        update(name,wallet=p["wallet"]-prices[item],inventory=inv_write(d)); return f"Compraste 1 {item}. Usa .inventario para verlo."
    if cmd==".diario":
        today=datetime.now().strftime("%Y-%m-%d")
        if p["daily"]==today: return "Ya reclamaste tu recompensa diaria. Vuelve mañana."
        update(name,daily=today,wallet=p["wallet"]+150); return "🎁 Reclamaste 150 monedas de recompensa diaria."
    if cmd==".trabajos": return "💼 Trabajos disponibles: "+", ".join(f"{job} ({val} monedas)" for job,val in JOBS)
    if cmd==".negocio":
        if len(a)>1 and a[1]=="comprar":
            left=cooldown_left(p,"negocio_comprar",21600)
            if left:return cooldown_message(left)
            if p["wallet"]<1000: return "Necesitas 1.000 monedas para comprar un negocio."
            businesses=[x for x in (p["business"] or "").split(",") if x]
            businesses.append("Tienda")
            update(name,wallet=p["wallet"]-1000,business=",".join(businesses)); apply_cooldown(name,p,"negocio_comprar"); return f"🏪 Compraste una tienda. Ahora tienes {len(businesses)} negocio(s). Cobra sus ganancias con .negocio cobrar."
        if len(a)>1 and a[1]=="cobrar":
            businesses=[x for x in (p["business"] or "").split(",") if x]
            if not businesses: return "No tienes negocio. Usa .negocio comprar."
            left=cooldown_left(p,"negocio_cobrar",18000)
            if left:return cooldown_message(left)
            gain=100*len(businesses)
            update(name,wallet=p["wallet"]+gain); apply_cooldown(name,p,"negocio_cobrar"); return f"🏪 Tus {len(businesses)} negocio(s) produjeron {money(gain)} monedas."
        return "Uso: .negocio comprar | .negocio cobrar"
    if cmd==".mascotas":
        owned=pets_read(p["pets"])
        if not owned:return "🐾 Aún no tienes mascotas. Adopta una con .adoptar Fénix."
        return "🐾 TUS MASCOTAS\n"+"\n".join(f"{i+1}. {pet_label(x)} · Fuerza {x.get('power',10)} · Nivel {x.get('level',1)}" for i,x in enumerate(owned))
    if cmd in (".alimentar",".jugar",".entrenar",".explorar",".evolucionar"):
        owned=pets_read(p["pets"])
        if not owned:return "Primero adopta una mascota con .adoptar MASCOTA."
        pet=owned[0]
        if cmd==".alimentar":
            d=inv_read(p["inventory"]); food=next((x for x in ("comida","sardina","trucha","salmón") if d.get(x,0)>0),None)
            if not food:return "No tienes comida. Pesca con .pescar o compra con .comprar comida."
            d[food]-=1; pet["power"]=min(100,int(pet.get("power",10))+1)
            update(name,inventory=inv_write(d),pets=pets_write(owned)); return f"🐾 Alimentaste a {pet_label(pet)} con {food}. Su fuerza aumentó un poco."
        if cmd==".jugar":return f"🎾 Jugaste con {pet_label(pet)}. ¡Su vínculo contigo mejoró!"
        if cmd==".entrenar":
            if p["wallet"]<50:return "Necesitas 50 monedas para entrenar."
            pet["power"]=min(100,int(pet.get("power",10))+5); pet["level"]=int(pet.get("level",1))+1
            update(name,wallet=p["wallet"]-50,pets=pets_write(owned)); return f"🏋️ {pet_label(pet)} entrenó. Fuerza: {pet['power']} · Nivel: {pet['level']} (-50 monedas)."
        if cmd==".explorar":
            val=random.randint(30,150); update(name,wallet=p["wallet"]+val); return f"🗺️ {pet_label(pet)} exploró y encontró {money(val)} monedas."
        if cmd==".evolucionar":
            if p["level"]<5:return "Necesitas nivel 5 para evolucionar."
            pet["power"]=min(100,int(pet.get("power",10))+15); pet["level"]=int(pet.get("level",1))+1
            update(name,pets=pets_write(owned)); return f"✨ ¡{pet_label(pet)} evolucionó! Fuerza: {pet['power']}."
    if cmd in (".pelear",".duelo"):
        try: parts=shlex.split(raw)
        except ValueError:return 'Uso: .pelear @jugador o .pelear "tu mascota" para aceptar un reto.'
        if len(parts)<2:return 'Uso: .pelear @jugador para retar o .pelear "mascota" para aceptar.'
        mine=pets_read(p["pets"])
        if not mine:return "Necesitas adoptar al menos una mascota para combatir. Usa .adoptar MASCOTA."
        if parts[1].startswith("@"):
            target=parts[1].lstrip("@"); other=player(target)
            if not other or target.lower()==name.lower():return "Jugador no válido."
            theirs=pets_read(other["pets"])
            if not theirs:return f"{target} todavía no tiene mascotas para combatir."
            left=cooldown_left(p,"pelea",240)
            if left:return cooldown_message(left)
            pending_fights[target.lower()]={"from":name,"pet":dict(mine[0]),"created":time.time()}
            broadcast(f"⚔️ ¡{name} desafía a @{target} con {pet_label(mine[0])} (Nivel {mine[0].get('level',1)})! Acepta con .pelear \"tu_mascota\". Ejemplo: .pelear \"Fénix\".","CODEVERSE")
            return f"⚔️ Reto enviado a @{target} con {pet_label(mine[0])}. Esperando que elija su mascota y acepte."
        challenge=pending_fights.get(name.lower())
        if not challenge:return "No tienes ningún reto pendiente. Para retar a alguien usa .pelear @jugador."
        if time.time()-challenge["created"]>180:
            pending_fights.pop(name.lower(),None); return "El reto expiró. Pide que te desafíen nuevamente."
        left=cooldown_left(p,"pelea",240)
        if left:return cooldown_message(left)
        challenger=challenge["from"]; cp=player(challenger)
        if not cp:
            pending_fights.pop(name.lower(),None); return "El jugador que te retó ya no está disponible."
        theirs=pets_read(cp["pets"]); enemy=challenge["pet"]
        defender=find_pet(mine," ".join(parts[1:]))
        if not defender:return "No encontré esa mascota en tu equipo. Usa .mascotas y acepta con .pelear \"nombre\"."
        if not theirs or not any(x.get("species")==enemy.get("species") and x.get("name")==enemy.get("name") for x in theirs):
            pending_fights.pop(name.lower(),None); return "La mascota del retador ya no está disponible."
        score_challenger=0; score_defender=0; log=[]
        moves=["Tormenta de cenizas","Explosión solar","Picada infernal","Llama astral","Golpe elemental"]
        power_challenger=max(1,int(enemy.get("power",10)))
        power_defender=max(1,int(defender.get("power",10)))
        for rnd in range(1,11):
            # La fuerza y el nivel influyen en quién consigue atacar cada ronda.
            chance=power_challenger/(power_challenger+power_defender)
            if random.random()<chance:
                move=random.choice(moves); score_challenger+=10
                log.append(f"R{rnd}: {pet_label(enemy)} — {move} ({score_challenger}-{score_defender})")
            else:
                move=random.choice(moves); score_defender+=10
                log.append(f"R{rnd}: {pet_label(defender)} — {move} ({score_challenger}-{score_defender})")
        if score_challenger==score_defender: winner="draw"
        else:winner="challenger" if score_challenger>score_defender else "defender"
        # Ambos jugadores reciben cooldown desde el momento en que termina el combate.
        apply_cooldown(name,p,"pelea"); apply_cooldown(challenger,cp,"pelea")
        pending_fights.pop(name.lower(),None)
        if winner=="draw":
            summary=f"⚔️ ¡EMPATE!\n{pet_label(enemy)} de @{challenger} VS {pet_label(defender)} de @{name}\nMarcador: {score_challenger} - {score_defender}\n\n"+"\n".join(log)
            return summary
        winning_pet=enemy if winner=="challenger" else defender
        winner_name=challenger if winner=="challenger" else name
        winner_player=cp if winner=="challenger" else p
        reward=random.randint(100,200); winning_pet["xp"]=int(winning_pet.get("xp",0))+20
        # Guardar experiencia y posible subida de nivel en el equipo del ganador.
        winning_team=theirs if winner=="challenger" else mine
        if winning_pet["xp"]>=100:
            winning_pet["xp"]-=100; winning_pet["level"]=int(winning_pet.get("level",1))+1; winning_pet["power"]=min(100,int(winning_pet.get("power",10))+2)
        update(winner_name,wallet=winner_player["wallet"]+reward,pets=pets_write(winning_team),xp=winner_player["xp"]+20)
        summary=(f"⚔️ ¡RESULTADO FINAL!\n{pet_label(enemy)} (Nv. {enemy.get('level',1)}) de @{challenger} VS {pet_label(defender)} (Nv. {defender.get('level',1)}) de @{name}\n"
                 f"Marcador: {score_challenger} - {score_defender}\n\n"+"\n".join(log)+f"\n\n🏆 ¡GANA @{winner_name}! +20 XP para {pet_label(winning_pet)}\n💰 Recompensa de pelea: +{money(reward)} monedas.")
        return summary
    if cmd in (".cf",".coinflip",".moneda"):
        if len(a)!=3 or not a[1].isdigit() or a[2].lower() not in ("cara","cruz","sello"):
            return "Uso: .cf CANTIDAD cara|cruz (también .coinflip CANTIDAD cara|cruz)"
        val=int(a[1]); choice="cruz" if a[2].lower()=="sello" else a[2].lower()
        if val<=0 or val>p["wallet"]:return "Cantidad inválida o saldo insuficiente."
        result=random.choice(("cara","cruz"))
        if result==choice:
            payout=int(val*1.9); new_cash=p["wallet"]-val+payout; update(name,wallet=new_cash)
            return f"🪙 Salió {result}. Ganaste {money(payout-val)} monedas.\nSaldo: {money(new_cash)}"
        new_cash=p["wallet"]-val; update(name,wallet=new_cash)
        return f"🪙 Salió {result}. Perdiste {money(val)} monedas.\nSaldo: {money(new_cash)}"
    if cmd==".policia": return f"🚔 Tu nivel de búsqueda es {p['wanted']}/5."
    if cmd==".fugarse":
        if p["wanted"]<=0:return "No tienes búsqueda policial."
        if random.random()<0.6:update(name,wanted=max(0,p["wanted"]-1));return "🏃 Escapaste. Tu nivel de búsqueda disminuyó."
        fine=min(p["wallet"],p["wanted"]*75);update(name,wallet=p["wallet"]-fine,wanted=0);return f"🚨 Te atraparon y pagaste {fine} monedas de multa."
    if cmd==".proteger":
        if p["wallet"]<100:return "Necesitas 100 monedas para activar protección."
        update(name,wallet=p["wallet"]-100,protection=int(time.time())+3600);return "🛡️ Protección contra robos activada durante una hora."
    if cmd==".casa":
        if len(a)>1 and a[1]=="comprar" and not p["house"] and p["wallet"]>=2000:
            update(name,wallet=p["wallet"]-2000,house="Casa básica");return "🏠 Compraste una casa básica."
        return "Tu casa: "+(p["house"] or "ninguna")+". Usa .casa comprar (2.000 monedas)."
    if cmd==".vehiculos": return "🚗 Vehículo: "+(p["vehicle"] or "ninguno")
    if cmd==".comprarcoche":
        if p["vehicle"]:return "Ya tienes un vehículo."
        if p["wallet"]<5000:return "Necesitas 5.000 monedas."
        update(name,wallet=p["wallet"]-5000,vehicle="Coche básico");return "🚗 Compraste un coche básico."
    if cmd==".viajar":
        if len(a)<2:return "Uso: .viajar CIUDAD (100 monedas)."
        if p["wallet"]<100:return "Necesitas 100 monedas para viajar."
        update(name,wallet=p["wallet"]-100);return f"✈️ Viajaste a {' '.join(a[1:])}."
    if cmd==".matrimonio": return "💍 La propuesta está registrada como función pendiente de aceptación del otro jugador."
    if cmd==".familia": return "👨‍👩‍👧 Tu familia virtual aún está vacía."
    if cmd==".misiones": return "📜 Misiones: trabaja, pesca y explora. Las recompensas por progreso se incorporarán después."
    if cmd==".recompensa": return "Usa .diario para reclamar tu recompensa diaria."
    if cmd==".nivel": return f"⭐ Nivel {p['level']} · experiencia {p['xp']}."
    if cmd==".logros": return f"🏅 Logros: jugador de CODEVERSE. Nivel actual: {p['level']}."
    if cmd in (".top",".ranking"):
        c=db(); rows=c.execute("SELECT username,wallet+bank AS total FROM players ORDER BY total DESC LIMIT 10").fetchall(); c.close()
        return "🏆 Ranking: "+" | ".join(f"{i+1}. {r['username']} ({money(r['total'])})" for i,r in enumerate(rows))

    return "No reconozco ese comando. Escribe .menu."

PAGE = r"""
<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CODEVERSE Chat</title><script src="https://cdn.socket.io/4.7.5/socket.io.min.js"></script>
<style>
*{box-sizing:border-box}body{margin:0;background:#dce2e5;color:#202c33;font-family:Arial,Helvetica,sans-serif;height:100vh}
button,input{font:inherit}.login{max-width:390px;margin:12vh auto;background:#fff;padding:30px;border-radius:12px;box-shadow:0 3px 14px #0001;text-align:center}
.login h1{font-size:25px;margin:0 0 8px;color:#075e54}.login p{color:#667781;font-size:14px;margin:0 0 20px}
.login form{display:flex;gap:8px}.login input{flex:1;min-width:0;padding:12px;border:1px solid #d1d7db;border-radius:8px}
button{border:0;border-radius:8px;padding:11px 16px;background:#128c7e;color:white;font-weight:600;cursor:pointer}
.app{height:100vh;max-width:1450px;margin:auto;background:#fff;display:grid;grid-template-columns:310px minmax(0,1fr);box-shadow:0 0 20px #0001}
.sidebar{border-right:1px solid #e9edef;display:flex;flex-direction:column;min-height:0}
.sidehead{height:64px;background:#f0f2f5;display:flex;align-items:center;justify-content:space-between;padding:0 18px;font-weight:700}
.brand{display:flex;align-items:center;gap:10px;color:#075e54}.brandicon{width:35px;height:35px;border-radius:50%;background:#128c7e;color:#fff;display:grid;place-items:center;font-size:19px}
.search{padding:10px 12px;background:#fff;border-bottom:1px solid #f0f2f5}.search input{width:100%;padding:10px 13px;border:0;border-radius:8px;background:#f0f2f5;outline:none}
.section{padding:13px 16px 7px;color:#128c7e;font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:.04em}
.playerlist{overflow:auto;flex:1}.player{padding:12px 15px;display:flex;align-items:center;gap:12px;border-bottom:1px solid #f4f5f6;cursor:pointer}
.player:hover{background:#f5f6f6}.avatar{width:43px;height:43px;border-radius:50%;background:#d9fdd3;color:#075e54;display:grid;place-items:center;font-weight:700}
.playername{font-size:14px;font-weight:600}.playerstatus{font-size:12px;color:#667781;margin-top:4px}
.chat{display:flex;flex-direction:column;min-width:0;min-height:0}
.chathead{height:64px;background:#f0f2f5;display:flex;align-items:center;gap:12px;padding:0 20px;border-bottom:1px solid #e9edef}
.chathead .avatar{width:40px;height:40px}.chat-title{font-size:15px;font-weight:600}.chat-sub{font-size:12px;color:#667781;margin-top:3px}
#feed{flex:1;overflow:auto;padding:22px 5%;background-color:#efeae2;background-image:radial-gradient(#d8d0c4 0.55px,transparent .55px);background-size:8px 8px}
.message{display:flex;margin:8px 0}.message.mine{justify-content:flex-end}.bubble{max-width:min(78%,560px);padding:8px 10px 6px;border-radius:8px;background:#fff;box-shadow:0 1px 1px #0001;font-size:14px;line-height:1.45;overflow-wrap:anywhere}
.mine .bubble{background:#d9fdd3}.meta{font-size:11px;color:#667781;font-weight:600;margin-bottom:3px}.stamp{font-size:10px;color:#8a969c;text-align:right;margin-top:4px}
.systemline{text-align:center;margin:12px 0}.systemline span{display:inline-block;background:#fff;padding:6px 12px;border-radius:7px;color:#667781;font-size:12px;box-shadow:0 1px 1px #0001}\n.commandrow{display:flex;justify-content:flex-start;margin:10px 0}.commandrow.result{margin-top:-5px}.commandrow.result .commandhead{color:#128c7e}.commandrow.input .commandhead{color:#168ac4}.commandcard{width:min(88%,560px);background:#fff;border-radius:10px;box-shadow:0 1px 2px #0002;overflow:hidden}.commandhead{display:flex;justify-content:space-between;align-items:center;padding:10px 12px 7px;font-weight:700;color:#168ac4}.quoted{margin:0 10px 8px;padding:8px 10px;background:#f4f4f4;border-left:5px solid #c21845;border-radius:7px}.quotedname{color:#c21845;font-weight:700;margin-bottom:4px}.quotedtext{color:#667781}.commandbody{padding:2px 12px 8px;font-size:15px;line-height:1.45;color:#202c33;white-space:pre-line}.commandtime{text-align:right;padding:0 12px 8px;color:#8a969c;font-size:11px}
.composer{padding:10px 16px;background:#f0f2f5;display:flex;gap:10px;align-items:center}.inputwrap{position:relative;flex:1;min-width:0}.inputwrap input{width:100%;box-sizing:border-box}.mentionbox{position:absolute;bottom:54px;left:0;right:0;background:#fff;border-radius:10px;box-shadow:0 3px 14px #0002;max-height:190px;overflow:auto;z-index:20}.mentionbox button{display:block;width:100%;text-align:left;background:#fff;color:#202c33;border-radius:0;padding:10px 14px}.mentionbox button:hover{background:#f0f2f5}.composer input{flex:1;min-width:0;padding:13px 15px;border:0;border-radius:24px;background:#fff;outline:none}
.send{width:43px;height:43px;border-radius:50%;padding:0;font-size:17px}
.hint{padding:8px 16px;background:#fff;color:#667781;font-size:11px;border-top:1px solid #f0f2f5}
.hidden{display:none!important}
@media(max-width:650px){.app{grid-template-columns:95px minmax(0,1fr)}.sidehead{padding:0;justify-content:center}.brandtext,.search,.section,.playerdetails{display:none}.player{justify-content:center;padding:12px 5px}.player .avatar{width:45px;height:45px}.chathead{padding:0 10px}#feed{padding:14px 10px}.bubble{max-width:90%}.composer{padding:8px}.hint{font-size:10px}}
</style></head><body>
<div id="login" class="login"><div class="brandicon" style="margin:0 auto 12px">✦</div><h1>CODEVERSE</h1><p>Entra al chat del mundo y juega con otros usuarios mediante comandos.</p>
<form onsubmit="join(event)"><input id="username" placeholder="Tu nombre de jugador" maxlength="20" required><button>Entrar</button></form></div>
<div id="app" class="app hidden">
<aside class="sidebar"><div class="sidehead"><div class="brand"><div class="brandicon">✦</div><span class="brandtext">CODEVERSE</span></div><span style="color:#667781;font-size:12px" id="onlineCount">En línea</span></div>
<div class="search"><input id="filter" placeholder="Buscar jugador" oninput="filterPlayers()"></div>
<div class="section">Jugadores del mundo</div><div class="playerlist" id="players">
<div class="player"><div class="avatar">✦</div><div class="playerdetails"><div class="playername">Chat global</div><div class="playerstatus">Conversación del mundo</div></div></div>
</div></aside>
<main class="chat"><header class="chathead"><div class="avatar">✦</div><div><div class="chat-title">Chat global de CODEVERSE</div><div class="chat-sub" id="chatStatus">Conectado al mundo</div></div></header>
<div id="feed"><div class="systemline"><span>Los mensajes y comandos de todos los jugadores aparecen aquí</span></div></div>
<div class="hint">Escribe <b>.menu</b> para consultar todos los comandos disponibles.</div>
<div class="composer"><div class="inputwrap"><input id="message" placeholder="Escribe un mensaje o comando..." autocomplete="off"><div id="mentionSuggestions" class="mentionbox hidden"></div></div><button class="send" onclick="send()">➤</button></div></main></div>
<script>
const socket=io();let me='';let knownPlayers=new Set();
function join(e){if(e)e.preventDefault();socket.emit('join',{username:document.getElementById('username').value.trim()})}
socket.on('joined',d=>{if(!d.ok){alert(d.error);return}me=d.username;document.getElementById('login').classList.add('hidden');document.getElementById('app').classList.remove('hidden');addPlayer(me);document.getElementById('chatStatus').textContent='Tú eres '+me;});
function addPlayer(n){if(knownPlayers.has(n))return;knownPlayers.add(n);const row=document.createElement('div');row.className='player';row.dataset.name=n.toLowerCase();const av=document.createElement('div');av.className='avatar';av.textContent=n.charAt(0).toUpperCase();const details=document.createElement('div');details.className='playerdetails';const name=document.createElement('div');name.className='playername';name.textContent=n;const status=document.createElement('div');status.className='playerstatus';status.textContent='En el mundo';details.append(name,status);row.append(av,details);document.getElementById('players').append(row);document.getElementById('onlineCount').textContent=knownPlayers.size+' jugador(es)';}
function filterPlayers(){const q=document.getElementById('filter').value.toLowerCase();document.querySelectorAll('.player[data-name]').forEach(x=>x.style.display=x.dataset.name.includes(q)?'flex':'none')}
function send(){const el=document.getElementById('message'),v=el.value.trim();if(!v)return;socket.emit('say',{text:v});el.value='';el.focus()}
socket.on('presence',d=>{const names=d.players||[];knownPlayers.clear();const list=document.getElementById('players');list.querySelectorAll('.player[data-name]').forEach(x=>x.remove());names.forEach(addPlayer);document.getElementById('onlineCount').textContent=knownPlayers.size+' jugador(es)'});
socket.on('message',m=>{if(m.kind==='system'&&m.text.includes('entró al mundo')){const n=m.text.split(' entró')[0];addPlayer(n)}const feed=document.getElementById('feed');const row=document.createElement('div');if(m.kind==='command_input'||m.kind==='command_result'){row.className='commandrow '+(m.kind==='command_input'?'input':'result');const card=document.createElement('div');card.className='commandcard';const head=document.createElement('div');head.className='commandhead';head.textContent=m.kind==='command_input'?'✦ '+m.who:'✦ CODEVERSE';card.append(head);if(m.kind==='command_input'){const quote=document.createElement('div');quote.className='quoted';const qtext=document.createElement('div');qtext.className='quotedtext';qtext.textContent=m.text;quote.append(qtext);card.append(quote)}else{const actor=document.createElement('div');actor.className='quoted';actor.textContent='Respuesta para @'+m.actor;const body=document.createElement('div');body.className='commandbody';body.textContent=m.text;card.append(actor,body)}const stamp=document.createElement('div');stamp.className='commandtime';stamp.textContent=m.time;card.append(stamp);row.append(card)}else if(m.kind==='system'){row.className='systemline';const pill=document.createElement('span');pill.textContent=m.text;row.append(pill)}else{row.className='message '+(m.who===me?'mine':'');const bubble=document.createElement('div');bubble.className='bubble';if(m.who!==me){const meta=document.createElement('div');meta.className='meta';meta.textContent=m.who;bubble.append(meta)}const txt=document.createElement('div');txt.textContent=m.text;const stamp=document.createElement('div');stamp.className='stamp';stamp.textContent=m.time;bubble.append(txt,stamp);row.append(bubble)}feed.append(row);feed.scrollTop=feed.scrollHeight});
function updateMentions(){const input=document.getElementById('message'),box=document.getElementById('mentionSuggestions');const before=input.value.slice(0,input.selectionStart);const match=before.match(/(?:^|\s)@([A-Za-z0-9_]*)$/);box.innerHTML='';if(!match){box.classList.add('hidden');return}const q=match[1].toLowerCase();const found=[...knownPlayers].filter(n=>n.toLowerCase().startsWith(q)&&n!==me).slice(0,8);if(!found.length){box.classList.add('hidden');return}found.forEach(n=>{const b=document.createElement('button');b.type='button';b.textContent='@'+n;b.onclick=()=>{const start=input.selectionStart;const left=input.value.slice(0,start).replace(/(?:^|\s)@[A-Za-z0-9_]*$/,(v)=>v.startsWith(' ')?' @'+n+' ':'@'+n+' ');input.value=left+input.value.slice(start);box.classList.add('hidden');input.focus()};box.append(b)});box.classList.remove('hidden')}
document.getElementById('message').addEventListener('input',updateMentions);
socket.on('profile',p=>{});
document.getElementById('message').addEventListener('keydown',e=>{if(e.key==='Enter')send()});
document.getElementById('username').addEventListener('keydown',e=>{if(e.key==='Enter')join(e)});
</script></body></html>
"""

@app.route("/")
def home(): return render_template_string(PAGE)
@socketio.on("join")
def on_join(data):
    name=(data or {}).get("username","").strip()
    if not re.fullmatch(r"[A-Za-z0-9_]{3,20}",name):
        emit("joined",{"ok":False,"error":"Nombre inválido: usa 3–20 letras, números o _."}); return
    with lock:
        c=db(); c.execute("INSERT OR IGNORE INTO players(username) VALUES(?)",(name,)); c.commit(); c.close()
    online[request.sid]=name; p=player(name)
    emit("joined",{"ok":True,"username":name,"profile":profile(p)})
    socketio.emit("presence", {"players": sorted(set(online.values()), key=str.lower)})
    broadcast(f"{name} entró al mundo.")
@socketio.on("say")
def on_say(data):
    name=online.get(request.sid)
    if not name:return
    raw=(data or {}).get("text","").strip()[:300]
    if not raw:return
    if raw.startswith("."):
        reply(command(name,raw),name,raw); socketio.emit("profile",profile(player(name)),room=request.sid)
    else:broadcast(raw,name,"chat")
@socketio.on("disconnect")
def on_disconnect():
    name=online.pop(request.sid,None)
    if name:
        broadcast(f"{name} salió del mundo.")
        socketio.emit("presence", {"players": sorted(set(online.values()), key=str.lower)})
init()
if __name__=="__main__":
    port = int(os.environ.get("PORT", "5000"))
    print(f"CODEVERSE escuchando en el puerto {port}")
    socketio.run(app,host="0.0.0.0",port=port)
