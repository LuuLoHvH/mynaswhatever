# NAS Panel

Painel de gerenciamento para o seu servidor, com design Apple-inspired.
Backend Flask + frontend HTML — embalados em Docker.

---

## Estrutura

```
nas-panel/
├── docker-compose.yml   ← configuração principal
├── Dockerfile           ← imagem do backend
├── requirements.txt     ← dependências Python
├── server.py            ← API Flask
└── frontend/
    └── index.html       ← UI
```

---

## Requisitos

- [Docker Desktop para Windows](https://www.docker.com/products/docker-desktop/)
- Nada mais.

---

## Configuração rápida

### 1. Clone / copie a pasta `nas-panel` para o Optiplex

### 2. Abra `docker-compose.yml` e ajuste:

```yaml
environment:
  NAS_PASSWORD: "sua-senha-aqui"   # mude isso
  NAS_NAME: "Optiplex NAS"         # nome que aparece no painel

volumes:
  # Descomente e ajuste os drives que quer expor:
  - d:/:/mnt/d
  - e:/:/mnt/e
```

### 3. Suba o container

```bash
# Na pasta nas-panel:
docker compose up -d
```

### 4. Acesse

| De onde          | URL                              |
|------------------|----------------------------------|
| Mesmo PC         | http://localhost:5000            |
| Rede local       | http://192.168.x.x:5000         |
| Tailscale        | http://100.x.x.x:5000           |

---

## Comandos úteis

```bash
docker compose logs -f         # logs em tempo real
docker compose restart         # reiniciar após editar config
docker compose down            # parar tudo
docker compose up -d --build   # rebuild da imagem
```

---

## Auto-start com Windows

O Docker Desktop já inicia automático com o Windows.
Certifique-se de que a opção **"Start Docker Desktop when you log in"**
está ativada nas configurações do Docker Desktop.

O container sobe automaticamente porque tem `restart: unless-stopped`.

---

## Sem Docker (Python direto)

```bash
pip install flask flask-cors psutil
python server.py
```

Acesse: http://localhost:5000
